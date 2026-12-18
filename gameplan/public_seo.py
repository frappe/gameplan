# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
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
CRAWLER_PATTERN = re.compile(
	r"googlebot|google-inspectiontool|googleother|adsbot-google|mediapartners-google"
	r"|bingbot|bingpreview|msnbot|duckduckbot|yandexbot|baiduspider|slurp|applebot|petalbot"
	r"|facebookexternalhit|facebookcatalog|meta-externalagent|twitterbot|linkedinbot"
	r"|slackbot|discordbot|telegrambot|whatsapp|skypeuripreview|redditbot|pinterestbot"
	r"|embedly|quora link preview|vkshare|w3c_validator|ia_archiver|archive\.org_bot"
	r"|gptbot|chatgpt-user|oai-searchbot|claudebot|claude-user|perplexitybot|ccbot"
	r"|\bbot\b|bot/|crawl|spider|lighthouse",
	re.IGNORECASE,
)


def is_crawler(user_agent: str | None = None) -> bool:
	if user_agent is None:
		req = getattr(frappe.local, "request", None)
		user_agent = req.headers.get("User-Agent", "") if req else ""
	return not user_agent or bool(CRAWLER_PATTERN.search(user_agent))


def _q(value):
	return quote(str(value), safe="")


def get_public_page():
	if not (request := getattr(frappe.local, "request", None)):
		return None
	path, anonymous = request.path.rstrip("/"), frappe.session.user == "Guest"
	if not public_access_enabled():
		if anonymous and path.startswith("/g/community/"):
			frappe.throw("Page not found", frappe.DoesNotExistError)
		return None
	try:
		with public_viewer():
			page = page_number(request.args.get("page"))
			seo = resolve_page(path, page, position_replies=anonymous)
		if not seo:
			return None
		page = seo.get("page", page)
		title = f"{seo.title} — Gameplan" + (f" — Page {page}" if page > 1 else "")
		full_path = page_path(seo.path, page)
		for k, v in (("breadcrumbs", []), ("spaces", []), ("discussion", None), ("comments", [])):
			seo.setdefault(k, v)
		seo.update(
			page=page,
			base_path=seo.path,
			path=full_path,
			heading=seo.title,
			title=title,
			description=text_preview(seo.get("description") or title),
			previous=page_path(seo.path, page - 1) if page > 1 else None,
			next=page_path(seo.path, page + 1) if seo.has_next else None,
			url=get_url(full_path),
			login="/login?" + urlencode({"redirect-to": full_path}),
		)
		if seo.discussion:
			vals = [seo.title, seo.description, seo.breadcrumbs, seo.discussion.get("comments_count")]
			ver = hashlib.sha256(frappe.as_json(vals).encode()).hexdigest()[:16]
			qs = urlencode({"discussion": seo.discussion.name, "v": ver})
			seo.image_url = get_url(f"/api/method/gameplan.share_cards.image?{qs}")
		moved = path != unquote(seo.base_path)
		positioned = anonymous and page > 1 and not request.args.get("page")
		if moved or positioned or (anonymous and request.args.get("page") == "1"):
			target = seo.path if anonymous else seo.base_path
			params = [(k, v) for k, v in request.args.items(multi=True) if not (anonymous and k == "page")]
			sep = "&" if "?" in target else "?"
			frappe.flags.redirect_location = target + (f"{sep}{urlencode(params)}" if params else "")
			raise frappe.Redirect(http_status_code=302 if positioned else 301)
		return seo
	except (frappe.DoesNotExistError, frappe.PermissionError):
		if anonymous:
			frappe.throw("Page not found", frappe.DoesNotExistError)
		return None


@contextmanager
def public_viewer():
	"""Isolate permission caches as Guest without altering the request's session."""
	values = {
		"session": frappe._dict(user="Guest", sid="Guest", data=frappe._dict()),
		"cache": {},
		"role_permissions": {},
		"user_perms": None,
		"new_doc_templates": {},
		"jenv_restricted": None,
		"jenv_unrestricted": None,
	}
	previous = {k: getattr(frappe.local, k, None) for k in values}
	try:
		for k, v in values.items():
			setattr(frappe.local, k, v)
		yield
	finally:
		for k, v in previous.items():
			setattr(frappe.local, k, v)


def page_number(value):
	if value is None:
		return 1
	if not value.isascii() or not value.isdecimal() or len(value) > 6 or int(value) < 1:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return int(value)


def page_path(path, page):
	return path + (f"?page={page}" if page > 1 else "")


def community_path(name):
	return f"/g/community/{_q(name)}/discussions"


def space_path(space):
	return f"/g/community/{_q(space.team)}/space/{_q(space.name)}/discussions"


def discussion_path(d):
	path = f"/g/community/{_q(d.team)}/space/{_q(d.project)}/discussion/{_q(d.name)}"
	return f"{path}/{_q(d.slug)}" if d.slug else path


def resolve_page(path, page, position_replies=True):
	if path == "/g":
		return feed_page(None, None, page)
	if m := re.fullmatch(r"/g(?:/community/[^/]+)?/space/[^/]+/discussion/([^/]+)(?:/[^/]+)?", path):
		return discussion_page(m[1], page, position_replies)
	if m := re.fullmatch(r"/g(?:/community/([^/]+))?/space/([^/]+)/discussions", path):
		return feed_page(m[1], m[2], page)
	if m := re.fullmatch(r"/g/community/([^/]+)/discussions", path):
		return feed_page(m[1], None, page)
	return None


def read_public_doc(doctype, name):
	doc = frappe.get_doc(doctype, name)
	checks = {
		"GP Team": lambda d: can_view_community("Guest", d) and is_anonymous_eligible_community(d),
		"GP Project": lambda d: can_view_space("Guest", d) and is_anonymous_eligible_space(d),
	}
	if not checks.get(doctype, lambda d: can_view_content("Guest", d))(doc):
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return doc


def paginated_rows(doctype, fields, filters, order, page, allow_empty=False):
	rows = public_list(doctype, fields, filters, order, (page - 1) * PAGE_SIZE, PAGE_SIZE + 1)
	if page > 1 and not rows and not allow_empty:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


def feed_page(community_id, space_id, page):
	filters, breadcrumbs, spaces = {}, [], []
	if not community_id and not space_id:
		title, path, description = "All discussions", "/g", "Public discussions on Gameplan."
	else:
		space = read_public_doc("GP Project", space_id) if space_id else None
		comm = read_public_doc("GP Team", space.team if space else community_id)
		breadcrumbs = [frappe._dict(title=comm.title, path=community_path(comm.name))]
		if space:
			filters, title, path, raw = (
				{"project": space.name},
				space.title,
				space_path(space),
				space.description,
			)
		else:
			filters, title, path, raw = (
				{"team": comm.name},
				comm.title,
				community_path(comm.name),
				comm.readme,
			)
			spaces = public_list("GP Project", ["name", "title", "team"], filters, "title asc", 0, PAGE_SIZE)
			for item in spaces:
				item.path = space_path(item)
		description = text_preview(raw) or f"Discussions in {title}."
	fields = ["name", "title", "content", "project", "team", "slug"]
	rows, has_next = paginated_rows("GP Discussion", fields, filters, "last_post_at desc, name desc", page)
	for row in rows:
		row.path, row.excerpt = discussion_path(row), text_preview(row.content)
	return frappe._dict(
		title=title,
		path=path,
		rows=rows,
		has_next=has_next,
		description=description,
		breadcrumbs=breadcrumbs,
		spaces=spaces,
	)


def discussion_page(name, page, position_replies=True):
	doc = read_public_doc("GP Discussion", name)
	space = read_public_doc("GP Project", doc.project)
	comm = read_public_doc("GP Team", space.team)
	if position_replies and not frappe.local.request.args.get("page"):
		page = linked_reply_page(doc.name, page)
	disc = doc.as_dict()
	disc.team = comm.name
	order = "creation asc, name asc"
	c_fields = ["name", "content", "owner", "creation", "deleted_at"]
	c_filters = {"reference_doctype": "GP Discussion", "reference_name": doc.name}
	comments, has_next = paginated_rows("GP Comment", c_fields, c_filters, order, page, allow_empty=True)
	p_fields = ["name", "title", "creation", {"options": ["title", "percentage"]}]
	p_filters = {"discussion": doc.name, "comment": ["is", "not set"], "opening_post": 0}
	polls, more_polls = paginated_rows("GP Poll", p_fields, p_filters, order, page, allow_empty=True)
	if page > 1 and not comments and not polls:
		frappe.throw("Page not found", frappe.DoesNotExistError)
	opening = (
		public_list("GP Poll", p_fields, {"discussion": doc.name, "opening_post": 1}, None, 0, 1)
		if page == 1
		else []
	)
	emb_f = {"discussion": doc.name, "comment": ["in", [c.name for c in comments if not c.deleted_at]]}
	embedded = public_list("GP Poll", p_fields, emb_f, order, 0, PAGE_SIZE)
	disc.content = public_html(disc.content)
	for c in comments:
		c.content = public_html(c.content) if not c.deleted_at else ""
	names = author_names([disc.owner, *(c.owner for c in comments)])
	for post in (disc, *comments):
		post.author_name = names.get(post.owner) or "Unknown"
		post.date = frappe.utils.format_date(post.creation, "d MMMM yyyy") if post.creation else ""
	return frappe._dict(
		title=disc.title,
		path=discussion_path(disc),
		rows=[],
		has_next=has_next or more_polls,
		page=page,
		polls=opening + polls + embedded,
		discussion=disc,
		description=text_preview(disc.content),
		comments=comments,
		breadcrumbs=[
			frappe._dict(title=comm.title, path=community_path(comm.name)),
			frappe._dict(title=space.title, path=space_path(space)),
		],
	)


def author_names(handles):
	return {p["handle"]: p["full_name"] for p in public_profiles(handles)}


def linked_reply_page(discussion, default):
	c_filters = {"reference_doctype": "GP Discussion", "reference_name": discussion}
	for param, doctype, filters in (
		("comment", "GP Comment", c_filters),
		("poll", "GP Poll", {"discussion": discussion, "opening_post": 0}),
	):
		name = frappe.local.request.args.get(param)
		if not name or name == "first_post":
			continue
		fields = ["name", "creation", *(["comment"] if param == "poll" else [])]
		if not (rows := public_list(doctype, fields, {**filters, "name": name}, None, 0, 1)):
			continue
		row = rows[0]
		if param == "poll" and row.comment:
			doctype, filters = "GP Comment", c_filters
			if not (
				rows := public_list(
					doctype, ["name", "creation"], {**filters, "name": row.comment}, None, 0, 1
				)
			):
				continue
			row = rows[0]
		elif param == "poll":
			filters["comment"] = ["is", "not set"]
		t = frappe.qb.DocType(doctype)
		cond = (t.creation < row.creation) | ((t.creation == row.creation) & (t.name <= row.name))
		pos = (
			frappe.qb.get_query(
				doctype, fields=[Count(t.name).as_("n")], filters=filters, ignore_permissions=False
			)
			.where(cond)
			.run(as_dict=True)[0]
			.n
		)
		return (pos - 1) // PAGE_SIZE + 1
	return default


def text_preview(content, limit=160):
	text = " ".join(BeautifulSoup(content or "", "html.parser").stripped_strings)
	if len(text) <= limit:
		return text
	cut = text[: limit - 1]
	if not text[limit - 1].isspace() and " " in cut:
		cut = cut.rsplit(" ", 1)[0]
	return cut.rstrip(" ,;:") + "…"


def public_html(content):
	return nh3.clean(content or "", link_rel="ugc nofollow noopener noreferrer")
