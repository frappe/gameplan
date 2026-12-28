# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Public list wrappers for anonymous visitors, routed through gameplan.extends.client.get_list."""

import frappe

from gameplan.extends.client import get_list
from gameplan.public_access import MAX_ROWS as MAX_ROWS
from gameplan.public_access import public_pagination

Fields = list | str | None
Filters = dict | list | str | None
Num = int | str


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


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def communities(
	fields: Fields = None,
	filters: Filters = None,
	order_by: str | None = None,
	start: Num = 0,
	limit: Num = 20,
):
	"""Communities a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Team", fields, filters, order_by, start, limit)


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def spaces(
	fields: Fields = None,
	filters: Filters = None,
	order_by: str | None = None,
	start: Num = 0,
	limit: Num = 20,
):
	"""Spaces a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Project", fields, filters, order_by, start, limit)


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def comments(
	fields: Fields = None,
	filters: Filters = None,
	order_by: str | None = None,
	start: Num = 0,
	limit: Num = 20,
):
	"""Replies a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Comment", fields, filters, order_by, start, limit)


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def polls(
	fields: Fields = None,
	filters: Filters = None,
	order_by: str | None = None,
	start: Num = 0,
	limit: Num = 20,
):
	"""Polls a logged-out visitor may read, cleaned for public view."""
	return public_list("GP Poll", fields, filters, order_by, start, limit)
