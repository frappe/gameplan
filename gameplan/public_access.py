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
	earlier = [method for method in frappe.get_hooks("get_website_user_home_page") if method != own]
	if earlier:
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
	endpoint, arguments = route
	doctype = arguments.get("doctype")
	allowed = (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method, frappe.api.v2.handle_rpc_call)
	if (
		doctype
		and is_public_doctype(doctype)
		and (doctype not in public_doctypes() or endpoint not in allowed)
	):
		frappe.throw("Not permitted", frappe.PermissionError)


def is_public_doctype(doctype: str) -> bool:
	key = doctype.strip().casefold()
	return any(key == name.casefold() for name in public_doctypes())


def limit_anonymous_request_rate():
	"""Limit public reads per site, IP and endpoint in fixed one-minute Redis windows."""
	import frappe.api.v2

	if not (route := anonymous_api_route()):
		return
	endpoint, arguments = route
	key = (
		"document"
		if endpoint in (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method)
		else (arguments.get("method") or "").split("/")[0]
	)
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


@frappe.whitelist(allow_guest=True)
def realtime_has_permission(doctype: str, name: str = "", ptype: str = "read"):
	"""Deny anonymous Gameplan rooms and Guest doctype rooms; check permission otherwise."""
	import gameplan

	if (gameplan.is_anonymous() and is_public_doctype(doctype)) or (gameplan.is_guest() and not name):
		frappe.throw("Not permitted", frappe.PermissionError)
	frappe.has_permission(doctype, doc=name, ptype=ptype, throw=True)
	return True


def public_access_audit() -> dict:
	"""Return public access configuration, communities/spaces with tiers, drift and problems."""
	from gameplan.visibility import find_anonymous_readable_drift

	fields = ["name", "title", "visibility", "visibility_set_by", "visibility_set_at", "archived_at"]
	switch_on = bool(cint(frappe.conf.get(PUBLIC_ACCESS_CONFIG_KEY)))
	enabled = public_access_enabled()
	signup_role = frappe.db.get_single_value("Portal Settings", "default_role") or ""
	spaces = frappe.get_all(
		"GP Project", fields=[*fields, "team", "is_anonymous_readable"], order_by="team asc, title asc"
	)
	for space in spaces:
		space.public_discussions = (
			frappe.db.count("GP Discussion", {"project": space.name}) if space.is_anonymous_readable else 0
		)
	drift = find_anonymous_readable_drift()
	problems = []
	if signup_role in UNSAFE_SIGNUP_ROLES:
		problems.append(
			f"Portal Settings gives every new self-registered account the {signup_role} role, which"
			" reads every General space. Set Default Role at Time of Signup to Gameplan Guest."
		)
	if drift:
		problems.append(
			"is_anonymous_readable disagrees with the tiers for spaces "
			+ ", ".join(drift)
			+ ". Save each of them (or their community) to recompute it."
		)
	if switch_on and not enabled:
		problems.append("Public access is switched on but demo mode keeps it off on this site.")
	return frappe._dict(
		switch_on=switch_on,
		public_access_enabled=enabled,
		signup_enabled=not cint(frappe.get_website_settings("disable_signup")),
		signup_role=signup_role,
		communities=frappe.get_all("GP Team", fields=fields, order_by="title asc"),
		spaces=spaces,
		drift=drift,
		problems=problems,
	)


def audit_public_access():
	"""Print the public access audit, and fail if it found a problem."""
	from gameplan.visibility import visibility_tier

	report = public_access_audit()
	print(
		f"Public access: {'ON' if report.public_access_enabled else 'off'}"
		f" ({PUBLIC_ACCESS_CONFIG_KEY}={int(report.switch_on)})"
	)
	print(
		f"Signup: open, new accounts get {report.signup_role or 'no Gameplan role'}"
		if report.signup_enabled
		else "Signup: closed"
	)
	for label, rows in (("Communities", report.communities), ("Spaces", report.spaces)):
		print(f"\n{label}")
		for row in rows:
			title = f"{row.team} / {row.title}" if label == "Spaces" else row.title
			who = (
				f"{row.visibility_set_by} on {row.visibility_set_at}"
				if row.visibility_set_by
				else "nobody yet (the tier it was created or migrated with)"
			)
			print(
				f"  {title} [{row.name}]: {visibility_tier(row.visibility)}"
				f"{'  (archived)' if row.archived_at else ''}\n      set by {who}"
			)
	public = [space for space in report.spaces if space.is_anonymous_readable]
	print(f"\nReadable without signing in{'' if report.public_access_enabled else ' once switched on'}:")
	for space in public:
		print(f"  {space.team} / {space.title} [{space.name}]: {space.public_discussions} discussion(s)")
	if not public:
		print("  nothing")
	if report.problems:
		print("\nProblems\n" + "\n".join(f"  - {problem}" for problem in report.problems))
		frappe.throw(f"Public access audit found {len(report.problems)} problem(s)")
	print("\nNo problems found. Check the lists above: is everything public meant to be?")
