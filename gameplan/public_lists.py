# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Public list wrappers for anonymous visitors, routed through gameplan.extends.client.get_list."""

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
