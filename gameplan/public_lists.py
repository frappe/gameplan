# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""The lists the public view of the app reads, for people who are not signed in.

frappe's own list route (`/api/v2/document/<doctype>`) is closed to them for Gameplan
doctypes (see `gameplan.public_access.refuse_generic_routes_for_anonymous`), because its
rows cannot be cleaned on the way out. These go through `gameplan.extends.client.get_list`
instead, which takes only public columns from an anonymous caller and cleans every row.

One endpoint per doctype rather than one taking a `doctype` argument: frappe-ui's useList
cannot pass the doctype to a custom URL, and a short fixed list is also the allowlist of
what the public view may list at all.
"""

import frappe

from gameplan.extends.client import get_list
from gameplan.public_access import MAX_ROWS as MAX_ROWS
from gameplan.public_access import public_pagination


def public_list(doctype, fields, filters, order_by, start, limit):
	start, limit = public_pagination(start, limit)
	rows = get_list(
		doctype=doctype,
		fields=frappe.parse_json(fields),
		filters=frappe.parse_json(filters),
		order_by=order_by,
		start=start,
		limit=limit,
	)
	frappe.response["has_next_page"] = len(rows) == limit
	return rows


@frappe.whitelist(allow_guest=True, methods=["GET"])
def communities(
	fields: list | str | None = None,
	filters: dict | list | str | None = None,
	order_by: str | None = None,
	start: int | str = 0,
	limit: int | str = 20,
):
	"""Communities a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Team", fields, filters, order_by, start, limit)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def spaces(
	fields: list | str | None = None,
	filters: dict | list | str | None = None,
	order_by: str | None = None,
	start: int | str = 0,
	limit: int | str = 20,
):
	"""Spaces a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Project", fields, filters, order_by, start, limit)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def comments(
	fields: list | str | None = None,
	filters: dict | list | str | None = None,
	order_by: str | None = None,
	start: int | str = 0,
	limit: int | str = 20,
):
	"""Replies a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Comment", fields, filters, order_by, start, limit)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def polls(
	fields: list | str | None = None,
	filters: dict | list | str | None = None,
	order_by: str | None = None,
	start: int | str = 0,
	limit: int | str = 20,
):
	"""Polls a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Poll", fields, filters, order_by, start, limit)
