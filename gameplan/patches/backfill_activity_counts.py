import frappe

from gameplan.activity_counts import recount_activity_counts


def execute():
	frappe.db.add_index("GP Reaction", ["user"])
	recount_activity_counts()
