import frappe

# Discourse's max_likes_per_day, max_edits_per_day and max_flags_per_day (D137).
DEFAULTS = {"reactions_day": 50, "edits_day": 30, "reports_day": 20}


def execute():
	"""Store the default daily limits a site has not saved yet, so turning them on starts there."""
	for field, default in DEFAULTS.items():
		# A missing Int reads as 0, which means no limit.
		if not frappe.db.exists("Singles", {"doctype": "GP Posting Settings", "field": field}):
			frappe.db.set_single_value("GP Posting Settings", field, default)
	frappe.clear_cache(doctype="GP Posting Settings")
