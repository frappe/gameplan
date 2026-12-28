# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Public access switch, request guards, bounded pagination and pre-flight audit."""

import time

import frappe
from frappe.utils import cint

from gameplan.public_payload import public_doctypes

PUBLIC_ACCESS_CONFIG_KEY = "gameplan_public_access_enabled"
MAX_ROWS = 1000
RATE_LIMIT_WINDOW_SECONDS = 60
UNSAFE_SIGNUP_ROLES = ("Gameplan Member", "Gameplan Admin", "System Manager")
ANONYMOUS_RATE_LIMITS = {
	"gameplan.api.search_sqlite": 30,
	"gameplan.api.get_search_filter_options": 30,
	"gameplan.gameplan.doctype.gp_discussion.api.get_discussions": 60,
	"gameplan.public_lists.communities": 60,
	"gameplan.public_lists.spaces": 60,
	"gameplan.public_lists.comments": 120,
	"gameplan.public_lists.polls": 120,
	"gameplan.api.get_public_user_info": 60,
	"gameplan.api.public_file": 600,
	"gameplan.share_cards.image": 120,
	"document": 120,
}


def public_pagination(start, limit):
	return max(cint(start), 0), max(1, min(cint(limit) or 20, MAX_ROWS))


def public_access_enabled() -> bool:
	from gameplan.demo.demo import demo_data_enabled

	return not demo_data_enabled() and bool(cint(frappe.conf.get(PUBLIC_ACCESS_CONFIG_KEY)))


def website_home_page(user: str) -> str | None:
	"""Route Guests at `/` to Gameplan only when no other app or setting sets a home page."""
	own = f"{__name__}.website_home_page"
	if earlier := [m for m in frappe.get_hooks("get_website_user_home_page") if m != own]:
		if page := frappe.get_attr(earlier[-1])(user):
			return page
	elif page := (frappe.get_hooks("website_user_home_page") or [None])[-1]:
		return page
	if (
		user == "Guest"
		and public_access_enabled()
		and not frappe.get_hooks("home_page")
		and not frappe.db.get_single_value("Website Settings", "home_page")
	):
		return "g"
	return None


def refuse_generic_routes_for_anonymous():
	"""Block generic Gameplan routes whose payloads bypass field and identity cleaning."""
	import frappe.api.v2

	if not (route := anonymous_api_route()):
		return
	ep, args = route
	dt = args.get("doctype")
	ok = (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method, frappe.api.v2.handle_rpc_call)
	if dt and is_public_doctype(dt) and (dt not in public_doctypes() or ep not in ok):
		frappe.throw("Not permitted", frappe.PermissionError)


def is_public_doctype(doctype: str) -> bool:
	key = doctype.strip().casefold()
	return any(key == name.casefold() for name in public_doctypes())


def limit_anonymous_request_rate():
	"""Limit public reads per site, IP and endpoint in fixed one-minute Redis windows."""
	import frappe.api.v2

	if not (route := anonymous_api_route()):
		return
	ep, args = route
	doc_eps = (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method)
	key = "document" if ep in doc_eps else (args.get("method") or "").split("/")[0]
	if not (limit := ANONYMOUS_RATE_LIMITS.get(key)):
		return
	window = int(time.time() // RATE_LIMIT_WINDOW_SECONDS)
	cache_key = frappe.cache.make_key(f"gameplan:public-rate:{key}:{frappe.local.request_ip}:{window}")
	if (count := frappe.cache.incrby(cache_key, 1)) == 1:
		frappe.cache.expire(cache_key, RATE_LIMIT_WINDOW_SECONDS * 2)
	if count > limit:
		frappe.throw("Too many requests. Wait a minute, or log in.", frappe.RateLimitExceededError)


def anonymous_api_route():
	import gameplan

	return api_route(getattr(frappe.local, "request", None)) if gameplan.is_anonymous() else None


def api_route(request):
	"""Return `(endpoint, arguments)` for API or `cmd` form requests, else None."""
	if not request:
		return None
	if cmd := (frappe.local.form_dict or {}).get("cmd"):
		from frappe.api.v1 import handle_rpc_call

		return handle_rpc_call, {"method": cmd}
	if not request.path.startswith("/api/"):
		return None
	from frappe.api import API_URL_MAP
	from werkzeug.exceptions import HTTPException

	try:
		return API_URL_MAP.bind_to_environ(request.environ).match()
	except HTTPException:
		return None


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def realtime_has_permission(doctype: str, name: str = "", ptype: str = "read"):
	"""Deny anonymous Gameplan rooms and Guest doctype rooms; check permission otherwise."""
	import gameplan

	if (gameplan.is_anonymous() and is_public_doctype(doctype)) or (gameplan.is_guest() and not name):
		frappe.throw("Not permitted", frappe.PermissionError)
	frappe.has_permission(doctype, doc=name, ptype=ptype, throw=True)
	return True


def signup_roles() -> tuple[list[str], str, str]:
	"""Return the roles a new signup gets, the settings page that gives them, and how to fix an unsafe one."""
	if frappe.get_meta("Website Settings").has_field("signup_roles"):
		# Read the rows, not frappe.get_website_settings, which can return a cached copy.
		row = {"parenttype": "Website Settings", "parentfield": "signup_roles"}
		roles = frappe.get_all("Has Role", filters=row, pluck="role", order_by="idx asc")
		return roles, "Website Settings", "Replace it with Gameplan Guest in Signup Roles."
	# Older Frappe, including version-16, keeps a single role in Portal Settings.
	role = frappe.db.get_single_value("Portal Settings", "default_role")
	fix = "Set Default Role at Time of Signup to Gameplan Guest."
	return [role] if role else [], "Portal Settings", fix


def public_access_audit() -> dict:
	"""Return public access configuration, communities/spaces with tiers, drift and problems."""
	from gameplan.visibility import find_anonymous_readable_drift

	fields = ["name", "title", "visibility", "visibility_set_by", "visibility_set_at", "archived_at"]
	switch_on, enabled = bool(cint(frappe.conf.get(PUBLIC_ACCESS_CONFIG_KEY))), public_access_enabled()
	roles, signup_settings, signup_fix = signup_roles()
	spaces = frappe.get_all(
		"GP Project", fields=[*fields, "team", "is_anonymous_readable"], order_by="team asc, title asc"
	)
	for s in spaces:
		s.public_discussions = (
			frappe.db.count("GP Discussion", {"project": s.name}) if s.is_anonymous_readable else 0
		)
	drift, problems = find_anonymous_readable_drift(), []
	for role in roles:
		if role in UNSAFE_SIGNUP_ROLES:
			problems.append(
				f"{signup_settings} gives every new self-registered account the {role} role, which"
				f" reads every General space. {signup_fix}"
			)
	if drift:
		problems.append(
			f"is_anonymous_readable disagrees with the tiers for spaces {', '.join(drift)}."
			" Save each of them (or their community) to recompute it."
		)
	if switch_on and not enabled:
		problems.append("Public access is switched on but demo mode keeps it off on this site.")
	return frappe._dict(
		switch_on=switch_on,
		public_access_enabled=enabled,
		signup_enabled=not cint(frappe.get_website_settings("disable_signup")),
		signup_roles=roles,
		communities=frappe.get_all("GP Team", fields=fields, order_by="title asc"),
		spaces=spaces,
		drift=drift,
		problems=problems,
	)


def audit_public_access():
	"""Print the public access audit, and fail if it found a problem."""
	from gameplan.visibility import visibility_tier

	r = public_access_audit()
	lines = [
		f"Public access: {'ON' if r.public_access_enabled else 'off'}"
		f" ({PUBLIC_ACCESS_CONFIG_KEY}={int(r.switch_on)})",
		f"Signup: open, new accounts get {', '.join(r.signup_roles) or 'no Gameplan role'}"
		if r.signup_enabled
		else "Signup: closed",
	]
	for label, rows in (("Communities", r.communities), ("Spaces", r.spaces)):
		lines.append(f"\n{label}")
		for row in rows:
			title = f"{row.team} / {row.title}" if label == "Spaces" else row.title
			who = (
				f"{row.visibility_set_by} on {row.visibility_set_at}"
				if row.visibility_set_by
				else "nobody yet (the tier it was created or migrated with)"
			)
			lines.append(
				f"  {title} [{row.name}]: {visibility_tier(row.visibility)}"
				f"{'  (archived)' if row.archived_at else ''}\n      set by {who}"
			)
	pub = [s for s in r.spaces if s.is_anonymous_readable]
	lines.append(f"\nReadable without signing in{'' if r.public_access_enabled else ' once switched on'}:")
	lines += [f"  {s.team} / {s.title} [{s.name}]: {s.public_discussions} discussion(s)" for s in pub] or [
		"  nothing"
	]
	print("\n".join(lines))
	if r.problems:
		print("\nProblems\n" + "\n".join(f"  - {p}" for p in r.problems))
		frappe.throw(f"Public access audit found {len(r.problems)} problem(s)")
	print("\nNo problems found. Check the lists above: is everything public meant to be?")
