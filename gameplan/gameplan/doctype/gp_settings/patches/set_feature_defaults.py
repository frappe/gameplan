import frappe
from frappe.model import no_value_fields


def execute():
	"""Store the default of each GP Settings field a site has not saved yet.

	A Single only gets its defaults when it is first created. A site that already had GP Settings
	reads a field added later as empty, so search, tags, polls and direct messages, which default
	to on, would all read as off.
	"""
	for df in frappe.get_meta("GP Settings").fields:
		if df.fieldtype in no_value_fields or df.default in (None, ""):
			continue
		if not frappe.db.exists("Singles", {"doctype": "GP Settings", "field": df.fieldname}):
			frappe.db.set_single_value("GP Settings", df.fieldname, df.default)
	frappe.clear_cache(doctype="GP Settings")
