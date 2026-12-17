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

	def collect(value, field=None):
		if isinstance(value, dict):
			for key, item in value.items():
				if key in DEBUG_FIELDS:
					continue
				collect(key)
				collect(item, key)
		elif isinstance(value, list | tuple):
			for item in value:
				collect(item, field)
		elif isinstance(value, str):
			if field == "option":
				# Poll choices are authored text, not account identifiers.
				return
			if field in AUTHORED_FIELDS:
				user_ids.update(user_ids_in_html(value))
			elif field in ERROR_TEXT_FIELDS:
				user_ids.update(ACCOUNT_EMAIL.findall(value))
			elif looks_like_user_id(value):
				user_ids.add(value)

	collect(payload)
	handles = handles_for(user_ids - {frappe.session.user})
	handles[frappe.session.user] = frappe.session.user

	def clean(value, field=None):
		if isinstance(value, dict):
			return frappe._dict(
				{clean(key): clean(item, key) for key, item in value.items() if key not in DEBUG_FIELDS}
			)
		if isinstance(value, list | tuple):
			return [clean(item, field) for item in value]
		if isinstance(value, str):
			if field == "option":
				return value
			if field in AUTHORED_FIELDS:
				return replace_user_ids_in_html(value, handles)
			if looks_like_user_id(value):
				return handles.get(value, "")
			if field in ERROR_TEXT_FIELDS:
				return ACCOUNT_EMAIL.sub(lambda match: handles.get(match.group(), ""), value)
		return value

	return clean(payload)


def hide_guest_identity_data(response, request=None):
	"""Clean Gameplan's JSON responses for Guests, including generic REST reads of Gameplan doctypes.

	Other apps on the site and file downloads are left as they are.
	"""
	if (
		not gameplan.is_guest()
		or not response.is_json
		or response.direct_passthrough
		or "attachment" in response.headers.get("Content-Disposition", "")
		or not is_gameplan_request(request or getattr(frappe.local, "request", None))
	):
		return
	try:
		payload = response.get_json()
		response.set_data(frappe.as_json(for_guest(payload)))
	except Exception:
		# Frappe logs hook errors and continues: never leave the uncleaned body in place.
		response.status_code = 500
		response.set_data(frappe.as_json({"message": "Unable to load account-safe data."}))
		frappe.log_error(title="Gameplan Guest payload")


def is_gameplan_request(request) -> bool:
	"""Whether a Guest's API response must be cleaned: anything except a request that is
	plainly another app's.

	Another app's request calls that app's own method, or names only doctypes outside
	Gameplan (another account's User document included). Everything else counts as
	Gameplan's, including a Frappe method whose request names no doctype, so a request
	shape not recognised here fails closed.
	"""
	from gameplan.public_access import api_route

	route = api_route(request)
	if not route:
		return False
	_endpoint, arguments = route
	method = frappe.override_whitelisted_method(arguments.get("method") or "")
	if "." in method:
		# A dotted path names its app. Bare names (run_doc_method, a document method in a
		# v2 route) are Frappe's and decided by the doctype below.
		app = method.split(".")[0]
		if app == "gameplan":
			return True
		if app != "frappe":
			return False
	doctypes = requested_doctypes(arguments, frappe.local.form_dict or {})
	if not doctypes:
		return True
	# Any spelling: the database matches table names without case.
	gameplan_doctypes = {
		name.casefold() for name in frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
	}
	if any(key in gameplan_doctypes for key in doctypes):
		return True
	# Gameplan's UI also reads the signed-in person's own User document.
	form = frappe.local.form_dict or {}
	return "user" in doctypes and (arguments.get("name") or form.get("name")) == frappe.session.user


def requested_doctypes(arguments, form):
	"""The doctypes a request names, casefolded: in its route, its form, the documents it
	sends (`doc`, `docs` or `document`, as JSON or parsed, one or a list), or the report it
	runs."""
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
	"""Resolve submitted mentions in one query; existing account IDs still work."""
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
