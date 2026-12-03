import frappe


def execute():
	"""Link older Badge notifications to their badge, read from "You earned the {title} badge."."""
	keys = {row.title: row.name for row in frappe.get_all("GP Badge", fields=["name", "title"])}
	rows = frappe.get_all(
		"GP Notification", filters={"type": "Badge", "badge": ("is", "not set")}, fields=["name", "message"]
	)
	for row in rows:
		title = (row.message or "").removeprefix("You earned the ").removesuffix(" badge.")
		if title in keys:
			frappe.db.set_value("GP Notification", row.name, "badge", keys[title], update_modified=False)
