# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Public access switch, request guards and bounded pagination."""

import time

import frappe
from frappe.utils import cint

from gameplan.public_payload import public_doctypes

PUBLIC_ACCESS_CONFIG_KEY = "gameplan_public_access_enabled"
MAX_ROWS = 1000
RATE_LIMIT_WINDOW_SECONDS = 60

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

	route = anonymous_api_route()
	if not route:
		return
	endpoint, arguments = route
	doctype = arguments.get("doctype")
	if not doctype or not is_public_doctype(doctype):
		return
	allowed = (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method, frappe.api.v2.handle_rpc_call)
	if doctype not in public_doctypes() or endpoint not in allowed:
		frappe.throw("Not permitted", frappe.PermissionError)


def is_public_doctype(doctype: str) -> bool:
	key = doctype.strip().casefold()
	return any(key == name.casefold() for name in public_doctypes())


def limit_anonymous_request_rate():
	"""Limit public reads per site, IP and endpoint in fixed one-minute Redis windows."""
	import frappe.api.v2

	route = anonymous_api_route()
	if not route:
		return
	endpoint, arguments = route
	key = (
		"document"
		if endpoint in (frappe.api.v2.read_doc, frappe.api.v2.execute_doc_method)
		else (arguments.get("method") or "").split("/")[0]
	)
	limit = ANONYMOUS_RATE_LIMITS.get(key)
	if not limit:
		return

	window = int(time.time() // RATE_LIMIT_WINDOW_SECONDS)
	cache_key = frappe.cache.make_key(f"gameplan:public-rate:{key}:{frappe.local.request_ip}:{window}")
	count = frappe.cache.incrby(cache_key, 1)
	if count == 1:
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


def audit_public_access():
	from gameplan.public_access_audit import audit_public_access as audit

	return audit()
