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
_VIS_PRIV = set("modified_by archived_by is_private visibility_set_by visibility_set_at".split())
_SPEC = {
	"GP Team": (
		"title icon image cover_image cover_image_position readme archived_at visibility",
		"owner",
		{"members": "GP Member"},
		_VIS_PRIV,
	),
	"GP Project": (
		"title description team icon readme discussions_count archived_at visibility is_anonymous_readable",
		"owner",
		{"members": "GP Member"},
		_VIS_PRIV | {"tasks_count"},
	),
	"GP Discussion": (
		"project team title content status slug last_post_at last_post_type last_post"
		" comments_count participants_count closed_at pinned_at pin_scope",
		"owner last_post_by closed_by pinned_by",
		{"tags": "GP Tag Link"},
		{"modified_by"},
	),
	"GP Comment": (
		"content reference_doctype reference_name edited_at deleted_at highlighted_at",
		"owner highlighted_by",
		{"tags": "GP Tag Link"},
		{"modified_by"},
	),
	"GP Poll": (
		"title multiple_answers anonymous discussion comment opening_post total_votes stopped_at",
		"owner",
		{"options": "GP Poll Option", "votes": "GP Poll Vote"},
		{"modified_by"},
	),
}
PUBLIC_FIELDS = {dt: set(s[0].split()) for dt, s in _SPEC.items()}
AUTHOR_FIELDS = {dt: set(s[1].split()) for dt, s in _SPEC.items()}
TABLE_FIELDS = {dt: s[2] for dt, s in _SPEC.items()}
PRIVATE_FIELDS = {dt: s[3] for dt, s in _SPEC.items()}
# Child doctypes omitted here (members, poll votes) come back empty.
PUBLIC_CHILD_FIELDS = {
	"GP Tag Link": {"name", "tag"},
	"GP Poll Option": {"name", "idx", "title", "percentage", "votes"},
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
	pub, auth, tbl = PUBLIC_FIELDS[doctype], AUTHOR_FIELDS[doctype], TABLE_FIELDS[doctype]
	nested, computed = NESTED_ROWS.get(doctype, ()), COMPUTED_FIELDS.get(doctype, ())
	for key, val in row.items():
		if key in auth:
			cleaned[key] = handles.get(val)
		elif key in tbl:
			keep = PUBLIC_CHILD_FIELDS.get(tbl[key])
			cleaned[key] = (
				[frappe._dict({k: v for k, v in dict(i).items() if k in keep}) for i in val]
				if keep and val
				else []
			)
		elif key in nested:
			cleaned[key] = [public_row(nested[key], r, handles) for r in val or []]
		elif key in RICH_TEXT_FIELDS and key in pub:
			cleaned[key] = replace_user_ids_in_html(val, handles, files)
		elif key in FILE_FIELDS.get(doctype, ()):
			cleaned[key] = files.get(val, val)
		elif key in STANDARD_PUBLIC_FIELDS or key in pub or key in computed:
			cleaned[key] = val
	if doctype == "GP Comment" and cleaned.get("deleted_at"):
		cleaned.content = None
	return cleaned


def collect_user_ids(doctype, row, user_ids):
	for key, val in row.items():
		if key in AUTHOR_FIELDS[doctype] and val:
			user_ids.add(val)
		elif key in RICH_TEXT_FIELDS and isinstance(val, str):
			user_ids.update(user_ids_in_html(val))
		elif key in NESTED_ROWS.get(doctype, ()):
			for nested_row in val or []:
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
		prefix, q, val = match.groups()
		if val in files:
			return f"{prefix}{q}{files[val]}{q}"
		return f"{prefix}{q}{handles.get(val) or ''}{q}" if looks_like_user_id(val) else match.group(0)

	return ATTRIBUTE.sub(replace, html)


def handles_for(user_ids) -> dict:
	if not (ids := [u for u in user_ids if u]):
		return {}
	rows = frappe.get_all("GP User Profile", filters={"user": ["in", ids]}, fields=["user", "name"], limit=0)
	return {p.user: p.name for p in rows}


def refuse(message):
	frappe.throw(message, frappe.PermissionError)


def public_list_fields(doctype, fields) -> list:
	"""Allow plain public columns and child-table requests only; rows are cleaned afterwards."""
	if doctype not in PUBLIC_FIELDS:
		refuse(f"{doctype} is not readable without signing in")
	if not (fields := frappe.parse_json(fields)):
		return ["name"]
	selected, allowed_cols = (
		[],
		STANDARD_PUBLIC_FIELDS | PUBLIC_FIELDS[doctype] | AUTHOR_FIELDS[doctype],
	)
	for field in fields if isinstance(fields, list) else [fields]:
		if field == "*":
			selected += (
				sorted(STANDARD_PUBLIC_FIELDS - {"doctype"})
				+ sorted(PUBLIC_FIELDS[doctype])
				+ sorted(AUTHOR_FIELDS[doctype])
			)
		elif isinstance(field, str) and IDENTIFIER.match(field) and field in allowed_cols:
			selected.append(field)
		elif (
			isinstance(field, dict)
			and len(field) == 1
			and (item := next(iter(field.items())))[0] in TABLE_FIELDS[doctype]
			and isinstance(item[1], list)
			and all(isinstance(n, str) and IDENTIFIER.match(n) for n in item[1])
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
	for c in conditions:
		if c.doctype != doctype:
			refuse("Filters on another doctype are not allowed without signing in")
		if not (isinstance(c.fieldname, str) and is_filterable_field(doctype, c.fieldname)):
			refuse(f"Filtering {doctype} by {c.fieldname!r} is not allowed without signing in")


def check_public_order_by(doctype, order_by):
	if not order_by:
		return
	for term in str(order_by).split(","):
		if not (m := ORDER_TERM.match(term)) or not is_filterable_field(doctype, m.group(1)):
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
	Disc = frappe.qb.DocType("GP Discussion")
	return frappe.qb.from_(Disc).select(Disc.name).where(Disc.project.isin(public_spaces_query()))


def public_authors(users) -> set:
	if not users:
		return set()
	Disc, Comm, Poll = (frappe.qb.DocType(dt) for dt in ("GP Discussion", "GP Comment", "GP Poll"))
	pub_discs = public_discussions_query()
	cols = (Disc.owner, Disc.last_post_by, Disc.closed_by, Disc.pinned_by)
	q = frappe.qb.from_(Disc).select(*cols).distinct()
	rows = q.where(
		Disc.project.isin(public_spaces_query()) & Criterion.any(c.isin(users) for c in cols)
	).run()
	found = {u for row in rows for u in row if u in users}
	for tbl, cond in (
		(Comm, (Comm.reference_doctype == "GP Discussion") & Comm.reference_name.isin(pub_discs)),
		(Poll, Poll.discussion.isin(pub_discs)),
	):
		found.update(
			frappe.qb.from_(tbl)
			.select(tbl.owner)
			.distinct()
			.where(cond & tbl.owner.isin(users))
			.run(pluck=True)
		)
	return found


def public_file_url(file_name) -> str:
	return f"/api/method/gameplan.api.public_file?fid={quote(str(file_name))}"


def public_file_urls(doctype, rows) -> dict:
	"""Map private URLs only to Files attached to the same row."""
	from gameplan.utils import file_reference_from_url

	refs = {}
	for row in rows:
		if (row_name := row.get("name")) is None:
			continue
		row_name = str(row_name)
		for key, val in row.items():
			if not isinstance(val, str):
				continue
			if key in RICH_TEXT_FIELDS and key in PUBLIC_FIELDS[doctype]:
				vals = (a for _, _, a in ATTRIBUTE.findall(val))
			elif key in FILE_FIELDS.get(doctype, ()):
				vals = (val,)
			else:
				continue
			for item in vals:
				if PRIVATE_FILES_PREFIX in item and (ref := file_reference_from_url(unescape(item))):
					if ref.file_url.startswith(PRIVATE_FILES_PREFIX):
						refs.setdefault(row_name, {})[item] = ref
	if not refs:
		return {}
	attached = frappe.get_all(
		"File",
		filters={"is_private": 1, "attached_to_doctype": doctype, "attached_to_name": ["in", list(refs)]},
		fields=["name", "file_url", "attached_to_name"],
		limit=0,
	)
	by_name = {f.name: f for f in attached}
	by_url = {(str(f.attached_to_name), f.file_url): f.name for f in attached}
	urls = {}
	for row_name, values in refs.items():
		for value, ref in values.items():
			n = by_name.get(ref.file_name)
			ok = n and str(n.attached_to_name) == row_name and n.file_url == ref.file_url
			if fname := (n.name if ok else by_url.get((row_name, ref.file_url))):
				urls.setdefault(row_name, {})[value] = public_file_url(fname)
	return urls


def for_guest(payload):
	"""Use profile handles for other accounts, without changing a Guest's own identity."""
	if not gameplan.is_guest():
		return payload
	user_ids = set()

	def walk(value, field=None, handles=None):
		if isinstance(value, dict):
			return frappe._dict(
				{
					walk(k, handles=handles): walk(v, k, handles)
					for k, v in value.items()
					if k not in DEBUG_FIELDS
				}
			)
		if isinstance(value, list | tuple):
			return [walk(item, field, handles) for item in value]
		if isinstance(value, str) and field != "option":
			if field in AUTHORED_FIELDS:
				if handles is not None:
					return replace_user_ids_in_html(value, handles)
				user_ids.update(user_ids_in_html(value))
			elif handles is None:
				if field in ERROR_TEXT_FIELDS:
					user_ids.update(ACCOUNT_EMAIL.findall(value))
				elif looks_like_user_id(value):
					user_ids.add(value)
			elif looks_like_user_id(value):
				return handles.get(value, "")
			elif field in ERROR_TEXT_FIELDS:
				return ACCOUNT_EMAIL.sub(lambda m: handles.get(m.group(), ""), value)
		return value

	walk(payload)
	handles = handles_for(user_ids - {frappe.session.user}) | {frappe.session.user: frappe.session.user}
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
		response.status_code = 500
		response.set_data(frappe.as_json({"message": "Unable to load account-safe data."}))
		frappe.log_error(title="Gameplan Guest payload")


def is_gameplan_request(request) -> bool:
	"""Fail closed: clean every Guest API response except requests plainly for another app."""
	from gameplan.public_access import api_route

	if not (route := api_route(request)):
		return False
	args = route[1]
	method = frappe.override_whitelisted_method(args.get("method") or "")
	if "." in method and (app := method.split(".")[0]) != "frappe":
		return app == "gameplan"
	form = frappe.local.form_dict or {}
	if not (doctypes := requested_doctypes(args, form)):
		return True
	gp = {n.casefold() for n in frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")}
	return bool(doctypes & gp) or (
		"user" in doctypes and (args.get("name") or form.get("name")) == frappe.session.user
	)


def requested_doctypes(args, form):
	names = [args.get("doctype"), form.get("doctype"), form.get("dt")]
	if isinstance(report := form.get("report_name"), str) and report:
		names.append(frappe.db.get_value("Report", report, "ref_doctype"))
	for key in ("doc", "docs", "document"):
		docs = form.get(key)
		if isinstance(docs, str):
			try:
				docs = frappe.parse_json(docs)
			except Exception:
				continue
		names += [
			d.get("doctype") for d in (docs if isinstance(docs, list) else [docs]) if isinstance(d, dict)
		]
	return {n.strip().casefold() for n in names if isinstance(n, str) and n.strip()}


def users_for_handles(identities):
	if not (handles := [i for i in identities if i and i != "_everyone_" and not looks_like_user_id(i)]):
		return {}
	rows = frappe.get_all(
		"GP User Profile", filters={"name": ["in", handles]}, fields=["name", "user"], limit=0
	)
	return {p.name: p.user for p in rows}


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def can_view_presence():
	"""Gameplan uses document updates, not Frappe's email-based viewer feed."""
	return not gameplan.is_anonymous() and not gameplan.is_guest()
