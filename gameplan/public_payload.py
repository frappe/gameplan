# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Allowlisted public and Guest payloads: field filtering, author handles, and public file URLs."""

import re
from html import unescape
from urllib.parse import quote

import frappe
from frappe.types.filter import Filters
from pypika import Criterion

import gameplan

STANDARD_PUBLIC_FIELDS = frozenset({"name", "creation", "modified", "idx", "docstatus", "doctype"})
PUBLIC_FIELDS = {
	doctype: set(fields.split())
	for doctype, fields in {
		"GP Team": "title icon image cover_image cover_image_position readme archived_at visibility",
		"GP Project": (
			"title description team icon readme discussions_count"
			" archived_at visibility is_anonymous_readable"
		),
		"GP Discussion": (
			"project team title content status slug last_post_at last_post_type last_post"
			" comments_count participants_count closed_at pinned_at pin_scope"
		),
		"GP Comment": "content reference_doctype reference_name edited_at deleted_at highlighted_at",
		"GP Poll": "title multiple_answers anonymous discussion comment opening_post total_votes stopped_at",
	}.items()
}
AUTHOR_FIELDS = {
	"GP Team": {"owner"},
	"GP Project": {"owner"},
	"GP Discussion": {"owner", "last_post_by", "closed_by", "pinned_by"},
	"GP Comment": {"owner", "highlighted_by"},
	"GP Poll": {"owner"},
}
TABLE_FIELDS = {
	"GP Team": {"members": "GP Member"},
	"GP Project": {"members": "GP Member"},
	"GP Discussion": {"tags": "GP Tag Link"},
	"GP Comment": {"tags": "GP Tag Link"},
	"GP Poll": {"options": "GP Poll Option", "votes": "GP Poll Vote"},
}
# Child doctypes omitted here (members, poll votes) come back empty.
PUBLIC_CHILD_FIELDS = {
	"GP Tag Link": {"name", "tag"},
	"GP Poll Option": {"name", "idx", "title", "percentage", "votes"},
}
# Classified private fields so tests catch newly added unclassified DocType fields.
_VISIBILITY_PRIVATE = set("modified_by archived_by is_private visibility_set_by visibility_set_at".split())
PRIVATE_FIELDS = {
	"GP Team": _VISIBILITY_PRIVATE,
	"GP Project": _VISIBILITY_PRIVATE | {"tasks_count"},
	"GP Discussion": {"modified_by"},
	"GP Comment": {"modified_by"},
	"GP Poll": {"modified_by"},
}
COMPUTED_FIELDS = {
	"GP Discussion": set(
		"last_unread_comment last_unread_poll is_bookmarked views"
		" project_title unread_count last_comment_content last_poll_title".split()
	)
}
NESTED_ROWS = {"GP Discussion": {"ongoing_polls": "GP Poll"}}
RICH_TEXT_FIELDS = frozenset({"content", "readme", "description"})
FILE_FIELDS = {"GP Team": {"image", "cover_image"}}
PRIVATE_FILES_PREFIX = "/private/files/"
MAX_PUBLIC_PROFILES = 100

ATTRIBUTE = re.compile(r"""(\s[\w:.-]+\s*=\s*)(["'])([^"']*)\2""")
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
ACCOUNT_EMAIL = re.compile(EMAIL.pattern.removeprefix("^").removesuffix("$"))
IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
ORDER_TERM = re.compile(r"^\s*([a-z_][a-z0-9_]*)(?:\s+(asc|desc))?\s*$", re.IGNORECASE)
AUTHORED_FIELDS = RICH_TEXT_FIELDS | {"title", "bio"}
ERROR_TEXT_FIELDS = {"_server_messages", "_error_message", "message", "error"}
DEBUG_FIELDS = {"exc", "exception", "traceback"}


def public_doctypes():
	return PUBLIC_FIELDS.keys()


def is_filterable_field(doctype, fieldname) -> bool:
	"""Exclude author fields from filters/sorts to prevent guessed-account probes."""
	return fieldname in STANDARD_PUBLIC_FIELDS or fieldname in PUBLIC_FIELDS.get(doctype, ())


def for_viewer(doctype, row):
	return rows_for_viewer(doctype, [row])[0]


def rows_for_viewer(doctype, rows):
	return public_rows(doctype, rows) if gameplan.is_anonymous() else for_guest(rows)


def public_rows(doctype, rows):
	if doctype not in PUBLIC_FIELDS:
		refuse(f"{doctype} is not readable without signing in")
	user_ids = set()
	for row in rows:
		collect_user_ids(doctype, row, user_ids)
	handles, files = handles_for(user_ids), public_file_urls(doctype, rows)
	return [public_row(doctype, row, handles, files.get(str(row.get("name")), {})) for row in rows]


def public_row(doctype, row, handles, files=None):
	files, cleaned = files or {}, frappe._dict()
	for key, value in row.items():
		if key in AUTHOR_FIELDS[doctype]:
			cleaned[key] = handles.get(value)
		elif key in TABLE_FIELDS[doctype]:
			keep = PUBLIC_CHILD_FIELDS.get(TABLE_FIELDS[doctype][key])
			cleaned[key] = (
				[frappe._dict({k: v for k, v in dict(item).items() if k in keep}) for item in value]
				if keep and value
				else []
			)
		elif key in NESTED_ROWS.get(doctype, ()):
			cleaned[key] = [public_row(NESTED_ROWS[doctype][key], r, handles) for r in value or []]
		elif key in RICH_TEXT_FIELDS and key in PUBLIC_FIELDS[doctype]:
			cleaned[key] = replace_user_ids_in_html(value, handles, files)
		elif key in FILE_FIELDS.get(doctype, ()):
			cleaned[key] = files.get(value, value)
		elif (
			key in STANDARD_PUBLIC_FIELDS
			or key in PUBLIC_FIELDS[doctype]
			or key in COMPUTED_FIELDS.get(doctype, ())
		):
			cleaned[key] = value
	if doctype == "GP Comment" and cleaned.get("deleted_at"):
		cleaned.content = None
	return cleaned


def collect_user_ids(doctype, row, user_ids):
	for key, value in row.items():
		if key in AUTHOR_FIELDS[doctype] and value:
			user_ids.add(value)
		elif key in RICH_TEXT_FIELDS and isinstance(value, str):
			user_ids.update(user_ids_in_html(value))
		elif key in NESTED_ROWS.get(doctype, ()):
			for nested_row in value or []:
				collect_user_ids(NESTED_ROWS[doctype][key], nested_row, user_ids)


def looks_like_user_id(value) -> bool:
	return value == "Administrator" or bool(EMAIL.match(value))


def user_ids_in_html(html):
	return {value for _, _, value in ATTRIBUTE.findall(html) if looks_like_user_id(value)}


def replace_user_ids_in_html(html, handles, files=None):
	if not html or not isinstance(html, str) or "=" not in html:
		return html
	files = files or {}

	def replace(match):
		prefix, quote_char, value = match.groups()
		if value in files:
			return f"{prefix}{quote_char}{files[value]}{quote_char}"
		if not looks_like_user_id(value):
			return match.group(0)
		return f"{prefix}{quote_char}{handles.get(value) or ''}{quote_char}"

	return ATTRIBUTE.sub(replace, html)


def handles_for(user_ids) -> dict:
	user_ids = [user for user in user_ids if user]
	if not user_ids:
		return {}
	profiles = frappe.get_all(
		"GP User Profile", filters={"user": ["in", user_ids]}, fields=["user", "name"], limit=0
	)
	return {profile.user: profile.name for profile in profiles}


def refuse(message):
	frappe.throw(message, frappe.PermissionError)


def public_list_fields(doctype, fields) -> list:
	"""Allow plain public columns and child-table requests only; rows are cleaned afterwards."""
	if doctype not in PUBLIC_FIELDS:
		refuse(f"{doctype} is not readable without signing in")
	if not (fields := frappe.parse_json(fields)):
		return ["name"]
	selected = []
	for field in fields if isinstance(fields, list) else [fields]:
		if field == "*":
			selected += (
				sorted(STANDARD_PUBLIC_FIELDS - {"doctype"})
				+ sorted(PUBLIC_FIELDS[doctype])
				+ sorted(AUTHOR_FIELDS[doctype])
			)
		elif (
			isinstance(field, str)
			and IDENTIFIER.match(field)
			and (is_filterable_field(doctype, field) or field in AUTHOR_FIELDS.get(doctype, ()))
		) or (
			isinstance(field, dict)
			and len(field) == 1
			and (item := next(iter(field.items())))[0] in TABLE_FIELDS[doctype]
			and isinstance(item[1], list)
			and all(isinstance(name, str) and IDENTIFIER.match(name) for name in item[1])
		):
			selected.append(field)
		else:
			refuse(f"{field!r} of {doctype} is not readable without signing in")
	return selected


def check_public_filters(doctype, filters):
	if not (filters := frappe.parse_json(filters)):
		return
	try:
		conditions = Filters(filters, doctype=doctype)
	except (TypeError, ValueError):
		refuse("Unrecognised filters")
	for condition in conditions:
		if condition.doctype != doctype:
			refuse("Filters on another doctype are not allowed without signing in")
		if not (isinstance(condition.fieldname, str) and is_filterable_field(doctype, condition.fieldname)):
			refuse(f"Filtering {doctype} by {condition.fieldname!r} is not allowed without signing in")


def check_public_order_by(doctype, order_by):
	for term in str(order_by or "").split(","):
		if not order_by:
			return
		match = ORDER_TERM.match(term)
		if not match or not is_filterable_field(doctype, match.group(1)):
			refuse(f"Sorting {doctype} by {term.strip()!r} is not allowed without signing in")


def public_profiles(handles) -> list[dict]:
	from gameplan.public_access import public_access_enabled

	handles = [h for h in (handles or []) if isinstance(h, str) and h]
	if not handles or not public_access_enabled():
		return []
	fields = ("full_name", "image", "image_background_color", "is_image_background_removed")
	profiles = frappe.get_all(
		"GP User Profile",
		filters={"name": ["in", handles[:MAX_PUBLIC_PROFILES]], "enabled": 1},
		fields=["name", "user", *fields],
		limit=0,
	)
	authors = public_authors([p.user for p in profiles])
	return [{"handle": p.name, **{f: p[f] for f in fields}} for p in profiles if p.user in authors]


def is_public_only_guest(user) -> bool:
	return gameplan.is_guest(user) and not frappe.db.exists("GP Guest Access", {"user": user})


def public_spaces_query():
	Project = frappe.qb.DocType("GP Project")
	return frappe.qb.from_(Project).select(Project.name).where(Project.is_anonymous_readable == 1)


def public_discussions_query():
	Discussion = frappe.qb.DocType("GP Discussion")
	return (
		frappe.qb.from_(Discussion)
		.select(Discussion.name)
		.where(Discussion.project.isin(public_spaces_query()))
	)


def public_authors(users) -> set:
	if not users:
		return set()
	Discussion, Comment, Poll = (frappe.qb.DocType(dt) for dt in ("GP Discussion", "GP Comment", "GP Poll"))
	public_discussions = public_discussions_query()
	columns = (Discussion.owner, Discussion.last_post_by, Discussion.closed_by, Discussion.pinned_by)
	rows = (
		frappe.qb.from_(Discussion)
		.select(*columns)
		.distinct()
		.where(Discussion.project.isin(public_spaces_query()) & Criterion.any(c.isin(users) for c in columns))
	).run()
	found = {user for row in rows for user in row if user in users}
	for table, parent in (
		(
			Comment,
			(Comment.reference_doctype == "GP Discussion") & Comment.reference_name.isin(public_discussions),
		),
		(Poll, Poll.discussion.isin(public_discussions)),
	):
		found.update(
			frappe.qb.from_(table)
			.select(table.owner)
			.distinct()
			.where(parent & table.owner.isin(users))
			.run(pluck=True)
		)
	return found


def public_file_url(file_name) -> str:
	return f"/api/method/gameplan.api.public_file?fid={quote(str(file_name))}"


def public_file_urls(doctype, rows) -> dict:
	"""Map private URLs only to Files attached to the same row."""
	from gameplan.utils import file_reference_from_url

	references = {}
	for row in rows:
		if row.get("name") is None:
			continue
		row_name = str(row["name"])
		for key, value in row.items():
			if not isinstance(value, str):
				continue
			if key in RICH_TEXT_FIELDS and key in PUBLIC_FIELDS[doctype]:
				values = (attr for _, _, attr in ATTRIBUTE.findall(value))
			elif key in FILE_FIELDS.get(doctype, ()):
				values = (value,)
			else:
				continue
			for item in values:
				if PRIVATE_FILES_PREFIX in item and (ref := file_reference_from_url(unescape(item))):
					if ref.file_url.startswith(PRIVATE_FILES_PREFIX):
						references.setdefault(row_name, {})[item] = ref
	if not references:
		return {}
	attached = frappe.get_all(
		"File",
		filters={
			"is_private": 1,
			"attached_to_doctype": doctype,
			"attached_to_name": ["in", list(references)],
		},
		fields=["name", "file_url", "attached_to_name"],
		limit=0,
	)
	by_name = {f.name: f for f in attached}
	by_url = {(str(f.attached_to_name), f.file_url): f.name for f in attached}
	urls = {}
	for row_name, values in references.items():
		for value, ref in values.items():
			named = by_name.get(ref.file_name)
			file_name = (
				named.name
				if named and str(named.attached_to_name) == row_name and named.file_url == ref.file_url
				else by_url.get((row_name, ref.file_url))
			)
			if file_name:
				urls.setdefault(row_name, {})[value] = public_file_url(file_name)
	return urls


def for_guest(payload):
	"""Use profile handles for other accounts, without changing a Guest's own identity."""
	if not gameplan.is_guest():
		return payload
	user_ids = set()

	def walk(value, field=None, handles=None):
		if isinstance(value, dict):
			items = ((k, v) for k, v in value.items() if k not in DEBUG_FIELDS)
			if handles is None:
				for k, v in items:
					walk(k)
					walk(v, k)
				return None
			return frappe._dict({walk(k, handles=handles): walk(v, k, handles) for k, v in items})
		if isinstance(value, list | tuple):
			if handles is None:
				for item in value:
					walk(item, field)
				return None
			return [walk(item, field, handles) for item in value]
		if isinstance(value, str) and field != "option":
			if field in AUTHORED_FIELDS:
				return (
					replace_user_ids_in_html(value, handles)
					if handles is not None
					else user_ids.update(user_ids_in_html(value))
				)
			if handles is None:
				if field in ERROR_TEXT_FIELDS:
					user_ids.update(ACCOUNT_EMAIL.findall(value))
				elif looks_like_user_id(value):
					user_ids.add(value)
				return None
			if looks_like_user_id(value):
				return handles.get(value, "")
			if field in ERROR_TEXT_FIELDS:
				return ACCOUNT_EMAIL.sub(lambda match: handles.get(match.group(), ""), value)
		return value

	walk(payload)
	handles = handles_for(user_ids - {frappe.session.user})
	handles[frappe.session.user] = frappe.session.user
	return walk(payload, handles=handles)


def hide_guest_identity_data(response, request=None):
	"""Clean Gameplan JSON responses for Guests; leave other apps and downloads untouched."""
	if (
		not gameplan.is_guest()
		or not response.is_json
		or response.direct_passthrough
		or "attachment" in response.headers.get("Content-Disposition", "")
		or not is_gameplan_request(request or getattr(frappe.local, "request", None))
	):
		return
	try:
		response.set_data(frappe.as_json(for_guest(response.get_json())))
	except Exception:
		# Never leave an uncleaned body in place if cleaning fails.
		response.status_code = 500
		response.set_data(frappe.as_json({"message": "Unable to load account-safe data."}))
		frappe.log_error(title="Gameplan Guest payload")


def is_gameplan_request(request) -> bool:
	"""Fail closed: clean every Guest API response except requests plainly for another app."""
	from gameplan.public_access import api_route

	if not (route := api_route(request)):
		return False
	_endpoint, arguments = route
	method = frappe.override_whitelisted_method(arguments.get("method") or "")
	if "." in method and (app := method.split(".")[0]) != "frappe":
		return app == "gameplan"
	form = frappe.local.form_dict or {}
	if not (doctypes := requested_doctypes(arguments, form)):
		return True
	gp_doctypes = {
		n.casefold() for n in frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
	}
	if any(key in gp_doctypes for key in doctypes):
		return True
	return "user" in doctypes and (arguments.get("name") or form.get("name")) == frappe.session.user


def requested_doctypes(arguments, form):
	names = [arguments.get("doctype"), form.get("doctype"), form.get("dt")]
	if isinstance(report := form.get("report_name"), str) and report:
		names.append(frappe.db.get_value("Report", report, "ref_doctype"))
	for key in ("doc", "docs", "document"):
		docs = form.get(key)
		if isinstance(docs, str):
			try:
				docs = frappe.parse_json(docs)
			except Exception:
				continue
		for doc in docs if isinstance(docs, list) else [docs]:
			if isinstance(doc, dict):
				names.append(doc.get("doctype"))
	return {name.strip().casefold() for name in names if isinstance(name, str) and name.strip()}


def users_for_handles(identities):
	handles = [i for i in identities if i and i != "_everyone_" and not looks_like_user_id(i)]
	if not handles:
		return {}
	return {
		p.name: p.user
		for p in frappe.get_all(
			"GP User Profile", filters={"name": ["in", handles]}, fields=["name", "user"], limit=0
		)
	}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def can_view_presence():
	"""Gameplan uses document updates, not Frappe's email-based viewer feed."""
	return not gameplan.is_anonymous() and not gameplan.is_guest()
