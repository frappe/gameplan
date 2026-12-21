# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt


import frappe
from frappe.database.query import Engine
from frappe.model.base_document import get_controller

import gameplan
from gameplan.public_access import public_pagination
from gameplan.public_payload import (
	check_public_filters,
	check_public_order_by,
	public_doctypes,
	public_list_fields,
	public_rows,
	refuse,
)


@frappe.whitelist()
def get_list(
	doctype: str | None = None,
	fields: str | list | None = None,
	filters: str | list | dict | None = None,
	order_by: str | None = None,
	start: int = 0,
	limit: int = 20,
	group_by: str | None = None,
	parent: str | None = None,
	debug: bool = False,
):
	check_permissions(doctype, parent)
	anonymous = gameplan.is_anonymous()
	if anonymous:
		start, limit = public_pagination(start, limit)
		if parent or group_by:
			refuse("Log in to do this.")
		fields = public_list_fields(doctype, fields)
		check_public_filters(doctype, filters)
		check_public_order_by(doctype, order_by)
		debug = False
	engine = Engine()
	query = engine.get_query(
		table=doctype,
		fields=fields,
		filters=filters,
		order_by=order_by,
		offset=start,
		limit=limit,
		group_by=group_by,
		# Anonymous calls bypass the generic Guest role check and apply row hooks below.
		ignore_permissions=anonymous,
		parent_doctype=parent if frappe.is_table(doctype) else None,
	)
	if anonymous:
		for condition in engine.get_permission_query_conditions(doctype):
			query = query.where(condition)
	query = apply_custom_filters(doctype, query)
	rows = query.run(as_dict=True, debug=debug)
	return public_rows(doctype, rows) if anonymous else rows


def check_permissions(doctype, parent):
	user = frappe.session.user
	if gameplan.is_anonymous(user) and doctype in public_doctypes():
		return
	if not frappe.has_permission(
		doctype, "select", user=user, parent_doctype=parent
	) and not frappe.has_permission(doctype, "read", user=user, parent_doctype=parent):
		frappe.throw(f"Insufficient Permission for {doctype}", frappe.PermissionError)


def apply_custom_filters(doctype, query):
	"""Apply custom filters to query"""
	controller = get_controller(doctype)
	if hasattr(controller, "get_list_query"):
		return_value = controller.get_list_query(query)
		if return_value is not None:
			query = return_value

	return query
