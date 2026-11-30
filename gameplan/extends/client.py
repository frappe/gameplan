# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt


import frappe
from frappe.model.base_document import get_controller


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
	query = frappe.qb.get_query(
		table=doctype,
		fields=fields,
		filters=filters,
		order_by=order_by,
		offset=start,
		limit=limit,
		group_by=group_by,
		ignore_permissions=False,
		# A child table's rows are scoped through its parent; on any other doctype,
		# get_query would treat `parent` as a parent table to join.
		parent_doctype=parent if frappe.is_table(doctype) else None,
	)
	query = apply_custom_filters(doctype, query)
	return query.run(as_dict=True, debug=debug)


def check_permissions(doctype, parent):
	user = frappe.session.user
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
