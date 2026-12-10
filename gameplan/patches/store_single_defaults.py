import frappe
from frappe.model import no_value_fields

SETTINGS = ("GP Settings", "GP Trust Settings", "GP Posting Settings", "GP Badge Settings")


def execute():
	"""Store the default of each settings field a site has not saved yet.

	A Single gets its defaults only when it is first created. On a site that already had it, a
	field added later reads as empty, so a limit reads as 0 and a switch as off.
	"""
	for doctype in SETTINGS:
		for df in frappe.get_meta(doctype).fields:
			if df.fieldtype in no_value_fields or df.default in (None, ""):
				continue
			if not frappe.db.exists("Singles", {"doctype": doctype, "field": df.fieldname}):
				frappe.db.set_single_value(doctype, df.fieldname, df.default)
		frappe.clear_cache(doctype=doctype)
