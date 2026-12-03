import frappe

INVITE_ROLES = {
	"Site admins only": "Admins only",
	"Community and site admins": "Admins and Community admins",
}


def execute():
	"""Rename the "Who can invite people" choices that said site admins."""
	role = frappe.db.get_single_value("GP Settings", "invite_role")
	if role in INVITE_ROLES:
		frappe.db.set_single_value("GP Settings", "invite_role", INVITE_ROLES[role])
	frappe.clear_cache(doctype="GP Settings")
