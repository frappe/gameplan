# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Use profile handles for other accounts, without changing a Guest's own identity."""

import re

import frappe

import gameplan
from gameplan.public_payload import (
	EMAIL,
	RICH_TEXT_FIELDS,
	handles_for,
	looks_like_user_id,
	replace_user_ids_in_html,
	user_ids_in_html,
)

ACCOUNT_EMAIL = re.compile(EMAIL.pattern.removeprefix("^").removesuffix("$"))
AUTHORED_FIELDS = RICH_TEXT_FIELDS | {"title", "bio"}
ERROR_TEXT_FIELDS = {"_server_messages", "_error_message", "message", "error"}
DEBUG_FIELDS = {"exc", "exception", "traceback"}


def for_guest(payload):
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

	route = api_route(request)
	if not route:
		return False
	_endpoint, arguments = route
	method = frappe.override_whitelisted_method(arguments.get("method") or "")
	if "." in method and (app := method.split(".")[0]) != "frappe":
		return app == "gameplan"
	form = frappe.local.form_dict or {}
	doctypes = requested_doctypes(arguments, form)
	if not doctypes:
		return True
	gameplan_doctypes = {
		name.casefold() for name in frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
	}
	if any(key in gameplan_doctypes for key in doctypes):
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
	handles = [
		identity
		for identity in identities
		if identity and identity != "_everyone_" and not looks_like_user_id(identity)
	]
	if not handles:
		return {}
	return {
		profile.name: profile.user
		for profile in frappe.get_all(
			"GP User Profile", filters={"name": ["in", handles]}, fields=["name", "user"], limit=0
		)
	}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def can_view_presence():
	"""Gameplan uses document updates, not Frappe's email-based viewer feed."""
	return not gameplan.is_anonymous() and not gameplan.is_guest()
