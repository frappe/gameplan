# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Public HTML uses the same permissions and field cleaning as anonymous API reads."""

import hashlib
import re
from contextlib import contextmanager
from urllib.parse import quote, unquote, urlencode

import frappe
import nh3
from bs4 import BeautifulSoup
from frappe.query_builder.functions import Count
from frappe.utils import get_url

from gameplan.permissions import can_view_community, can_view_content, can_view_space
from gameplan.public_access import public_access_enabled
from gameplan.public_lists import public_list
from gameplan.public_payload import public_profiles
from gameplan.visibility import is_anonymous_eligible_community, is_anonymous_eligible_space

PAGE_SIZE = 50
COMMUNITY_PATH = r"/g/community/([^/]+)"
SPACE_PATH = COMMUNITY_PATH + r"/space/([^/]+)"
DISCUSSION_ROUTE = re.compile(SPACE_PATH + r"/discussion/([^/]+)(?:/([^/]+))?/?$")


def get_public_page():
	request = getattr(frappe.local, "request", None)
	if not request:
		return None
	path = request.path.rstrip("/")
	if not public_access_enabled():
		if frappe.session.user == "Guest" and path.startswith("/g/community/"):
			frappe.throw("Page not found", frappe.DoesNotExistError)
		return None
	anonymous = frappe.session.user == "Guest"
	try:
		with public_viewer():
			page = page_number(request.args.get("page"))
			seo = resolve_page(path, page, position_replies=anonymous)
		if seo:
			page = seo.get("page", page)
			seo.page = page
			seo.path = page_path(seo.path, page)
			seo.url = get_url(seo.path)
			# The page's own name for its h1; the site suffix belongs only in <title>.
			seo.heading = seo.title
			seo.title = f"{seo.title} — Gameplan" + (f" — Page {page}" if page > 1 else "")
			seo.description = text_preview(seo.get("description") or seo.title)
			if seo.discussion:
				card_values = [
					seo.title,
					seo.description,
					seo.breadcrumbs,
					seo.discussion.get("comments_count"),
				]
				version = hashlib.sha256(frappe.as_json(card_values).encode()).hexdigest()[:16]
				seo.image_url = get_url(
					"/api/method/gameplan.share_cards.image?"
					+ urlencode({"discussion": seo.discussion.name, "v": version})
				)
			seo.previous = page_path(seo.base_path, page - 1) if page > 1 else None
			seo.next = page_path(seo.base_path, page + 1) if seo.has_next else None
			seo.login = "/login?" + urlencode({"redirect-to": seo.path})
			moved = path != unquote(seo.base_path)
			# Only visitors read paginated replies; members' links keep their own parameters.
			positioned = anonymous and page > 1 and not request.args.get("page")
			if moved or positioned or (anonymous and request.args.get("page") == "1"):
				target = seo.path if anonymous else seo.base_path
				# Keep app parameters such as ?draft=comment; a visitor's page is already in seo.path.
				params = [
					(key, value)
					for key, value in request.args.items(multi=True)
					if not (anonymous and key == "page")
				]
				frappe.flags.redirect_location = target + (
					("&" if "?" in target else "?") + urlencode(params) if params else ""
				)
				# A deleted reply can move a linked reply to another page, so that move is temporary.
				raise frappe.Redirect(http_status_code=302 if positioned else 301)
		return seo
	except (frappe.DoesNotExistError, frappe.PermissionError):
		if anonymous:
			frappe.throw("Page not found", frappe.DoesNotExistError)
		return None


@contextmanager
def public_viewer():
	# Isolate permission caches without changing the visitor's session or request arguments.
	values = {
		"session": frappe._dict(user="Guest", sid="Guest", data=frappe._dict()),
		"cache": {},
		"role_permissions": {},
		"user_perms": None,
		"new_doc_templates": {},
		"jenv_restricted": None,
		"jenv_unrestricted": None,
	}
	previous = {key: getattr(frappe.local, key, None) for key in values}
	try:
		for key, value in values.items():
			setattr(frappe.local, key, value)
		yield
	finally:
		for key, value in previous.items():
			setattr(frappe.local, key, value)


def page_number(value):
	if value is None:
		return 1
	if not value.isascii() or not value.isdecimal() or len(value) > 6 or int(value) < 1:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return int(value)


def page_path(path, page):
	return path + (f"?page={page}" if page > 1 else "")


def community_path(name):
	return f"/g/community/{quote(str(name), safe='')}/discussions"


def space_path(space):
	return (
		f"/g/community/{quote(str(space.team), safe='')}/space/{quote(str(space.name), safe='')}/discussions"
	)


def discussion_path(discussion):
	path = (
		f"/g/community/{quote(str(discussion.team), safe='')}/space/"
		f"{quote(str(discussion.project), safe='')}/discussion/{quote(str(discussion.name), safe='')}"
	)
	# A title with no ASCII letters or digits has an empty slug; the route works without it.
	return f"{path}/{quote(discussion.slug, safe='')}" if discussion.slug else path


def resolve_page(path, page, position_replies=True):
	if path == "/g":
		return all_discussions_page(page)
	if match := re.fullmatch(r"/g/space/[^/]+/discussion/([^/]+)(?:/[^/]+)?", path):
		return discussion_page(match[1], page, position_replies)
	if match := re.fullmatch(r"/g/space/([^/]+)/discussions", path):
		return feed_page(None, match[1], page)
	if match := DISCUSSION_ROUTE.fullmatch(path):
		return discussion_page(match[3], page, position_replies)
	if match := re.fullmatch(SPACE_PATH + r"/discussions", path):
		return feed_page(match[1], match[2], page)
	if match := re.fullmatch(COMMUNITY_PATH + r"/discussions", path):
		return feed_page(match[1], None, page)
	return None


def read_public_doc(doctype, name):
	doc = frappe.get_doc(doctype, name)
	if doctype == "GP Team":
		allowed = can_view_community("Guest", doc) and is_anonymous_eligible_community(doc)
	elif doctype == "GP Project":
		allowed = can_view_space("Guest", doc) and is_anonymous_eligible_space(doc)
	else:
		allowed = can_view_content("Guest", doc)
	if not allowed:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return doc


def paginated_rows(doctype, fields, filters, order, page, allow_empty=False):
	rows = public_list(doctype, fields, filters, order, (page - 1) * PAGE_SIZE, PAGE_SIZE + 1)
	if page > 1 and not rows and not allow_empty:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def all_discussions_page(page):
	"""What a person sees at /g: every public discussion, newest activity first."""
	rows, has_next = paginated_rows(
		"GP Discussion",
		["name", "title", "content", "project", "team", "slug"],
		{},
		"last_post_at desc, name desc",
		page,
	)
	for row in rows:
		row.path = discussion_path(row)
		row.excerpt = text_preview(row.content)
	seo = page_data("All discussions", "/g", rows, has_next)
	seo.description = "Public discussions on Gameplan."
	return seo


def feed_page(community_id, space_id, page):
	space = read_public_doc("GP Project", space_id) if space_id else None
	community = read_public_doc("GP Team", space.team if space else community_id)
	filters = {"team": community.name}
	path = community_path(community.name)
	breadcrumbs = [frappe._dict(title=community.title, path=path)]
	title = community.title
	description = community.readme
	if space:
		filters = {"project": space.name}
		path = space_path(space)
		breadcrumbs = [frappe._dict(title=community.title, path=community_path(community.name))]
		title = space.title
		description = space.description
	rows, has_next = paginated_rows(
		"GP Discussion",
		["name", "title", "content", "project", "team", "slug"],
		filters,
		"last_post_at desc, name desc",
		page,
	)
	for row in rows:
		row.path = discussion_path(row)
		row.excerpt = text_preview(row.content)
	seo = page_data(title, path, rows, has_next)
	seo.description = text_preview(description) or f"Discussions in {title}."
	seo.breadcrumbs = breadcrumbs
	seo.spaces = (
		public_list(
			"GP Project", ["name", "title", "team"], {"team": community.name}, "title asc", 0, PAGE_SIZE
		)
		if not space_id
		else []
	)
	for space in seo.spaces:
		space.path = space_path(space)
	return seo


def discussion_page(name, page, position_replies=True):
	doc = read_public_doc("GP Discussion", name)
	space = read_public_doc("GP Project", doc.project)
	community = read_public_doc("GP Team", space.team)
	if position_replies and not frappe.local.request.args.get("page"):
		page = linked_reply_page(doc.name, page)
	discussion = doc.as_dict()
	discussion.team = community.name
	comments, has_next = paginated_rows(
		"GP Comment",
		["name", "content", "owner", "creation", "deleted_at"],
		{"reference_doctype": "GP Discussion", "reference_name": doc.name},
		"creation asc, name asc",
		page,
		allow_empty=True,
	)
	poll_fields = ["name", "title", "creation", {"options": ["title", "percentage"]}]
	# Thread polls are paginated like replies; the opening post's poll belongs to page 1.
	polls, more_polls = paginated_rows(
		"GP Poll",
		poll_fields,
		{"discussion": doc.name, "comment": ["is", "not set"], "opening_post": 0},
		"creation asc, name asc",
		page,
		allow_empty=True,
	)
	if page > 1 and not comments and not polls:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	has_next = has_next or more_polls
	opening_polls = (
		public_list("GP Poll", poll_fields, {"discussion": doc.name, "opening_post": 1}, None, 0, 1)
		if page == 1
		else []
	)
	embedded_polls = public_list(
		"GP Poll",
		poll_fields,
		{"discussion": doc.name, "comment": ["in", [c.name for c in comments if not c.deleted_at]]},
		"creation asc, name asc",
		0,
		PAGE_SIZE,
	)
	seo = page_data(discussion.title, discussion_path(discussion), [], has_next)
	seo.page = page
	seo.polls = opening_polls + polls + embedded_polls
	seo.discussion = discussion
	seo.discussion.content = public_html(discussion.content)
	seo.description = text_preview(discussion.content)
	seo.comments = comments
	for comment in comments:
		comment.content = public_html(comment.content) if not comment.deleted_at else ""
	# Owners arrive as profile handles. The page shows the name and date the app shows.
	names = author_names([discussion.owner, *(comment.owner for comment in comments)])
	for post in (discussion, *comments):
		post.author_name = names.get(post.owner) or "Unknown"
		post.date = readable_date(post.creation)
	seo.breadcrumbs = [
		frappe._dict(title=community.title, path=community_path(community.name)),
		frappe._dict(title=space.title, path=space_path(space)),
	]
	return seo


def author_names(handles):
	"""Full names of public authors, keyed by profile handle."""
	return {profile["handle"]: profile["full_name"] for profile in public_profiles(handles)}


def readable_date(value):
	return frappe.utils.format_date(value, "d MMMM yyyy") if value else ""


def linked_reply_page(discussion, default):
	for parameter, doctype, filters in (
		("comment", "GP Comment", {"reference_doctype": "GP Discussion", "reference_name": discussion}),
		# The opening post's poll is on page 1, with the opening post.
		("poll", "GP Poll", {"discussion": discussion, "opening_post": 0}),
	):
		name = frappe.local.request.args.get(parameter)
		if not name or name == "first_post":
			continue
		fields = ["name", "creation"] + (["comment"] if parameter == "poll" else [])
		rows = public_list(doctype, fields, {**filters, "name": name}, None, 0, 1)
		if not rows:
			continue
		row = rows[0]
		if parameter == "poll":
			if row.comment:
				doctype = "GP Comment"
				filters = {"reference_doctype": "GP Discussion", "reference_name": discussion}
				rows = public_list(
					doctype, ["name", "creation"], {**filters, "name": row.comment}, None, 0, 1
				)
				if not rows:
					continue
				row = rows[0]
			else:
				filters["comment"] = ["is", "not set"]
		table = frappe.qb.DocType(doctype)
		position = (
			frappe.qb.get_query(
				doctype, fields=[Count(table.name).as_("total")], filters=filters, ignore_permissions=False
			)
			.where(
				(table.creation < row.creation)
				| ((table.creation == row.creation) & (table.name <= row.name))
			)
			.run(as_dict=True)[0]
			.total
		)
		return (position - 1) // PAGE_SIZE + 1
	return default


def page_data(title, path, rows, has_next):
	return frappe._dict(
		title=title,
		path=path,
		base_path=path,
		rows=rows,
		has_next=has_next,
		breadcrumbs=[],
		spaces=[],
		discussion=None,
		comments=[],
	)


def text_preview(content, limit=160):
	"""Plain text of at most `limit` characters, cut at a word boundary with an ellipsis."""
	text = " ".join(BeautifulSoup(content or "", "html.parser").stripped_strings)
	if len(text) <= limit:
		return text
	cut = text[: limit - 1]
	if not text[limit - 1].isspace() and " " in cut:
		cut = cut.rsplit(" ", 1)[0]
	return cut.rstrip(" ,;:") + "…"


def public_html(content):
	# Standalone HTML must not admit document-level tags such as meta refresh.
	return nh3.clean(content or "", link_rel="ugc nofollow noopener noreferrer")
