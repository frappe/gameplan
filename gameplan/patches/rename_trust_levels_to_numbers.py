import frappe

SETTINGS = "GP Trust Settings"
PREFIXES = {
	"new_": "level0_",
	"basic_": "level1_",
	"contributor_": "level2_",
	"regular_": "level3_",
	"leader_": "level4_",
}
LEVELS = {
	"New": "Level 0",
	"Basic": "Level 1",
	"Contributor": "Level 2",
	"Regular": "Level 3",
	"Leader": "Level 4",
}
ACTIONS = {"Regular Promotion": "Level 3 Promotion", "Regular Demotion": "Level 3 Demotion"}
DIRECT_MESSAGE_ROLES = {
	"Basic trust level and up": "Level 1 and up",
	"Contributor trust level and up": "Level 2 and up",
}


def execute():
	"""Trust levels are Level 0 to Level 4. Rename their settings and every stored name."""
	rename_settings()
	for old, new in LEVELS.items():
		frappe.db.set_value(
			"GP Team", {"approval_min_level": old}, "approval_min_level", new, update_modified=False
		)
		for field in ("previous_level", "level"):
			frappe.db.set_value("GP Moderation Log", {field: old}, field, new, update_modified=False)
	for old, new in ACTIONS.items():
		frappe.db.set_value("GP Moderation Log", {"action": old}, "action", new, update_modified=False)
	role = frappe.db.get_single_value("GP Settings", "direct_message_role")
	if role in DIRECT_MESSAGE_ROLES:
		frappe.db.set_single_value("GP Settings", "direct_message_role", DIRECT_MESSAGE_ROLES[role])
	frappe.clear_cache(doctype="GP Settings")


def rename_settings():
	# The settings are a Single, so each value is a row in tabSingles keyed by field name.
	stored = frappe.get_all("Singles", filters={"doctype": SETTINGS}, pluck="field", order_by="field")
	for old in stored:
		new = new_field(old)
		if not new:
			continue
		# An earlier patch may have stored a default under the new name. The old row holds the real value.
		frappe.db.delete("Singles", {"doctype": SETTINGS, "field": new})
		frappe.db.sql(
			"update `tabSingles` set field = %s where doctype = %s and field = %s",
			(new, SETTINGS, old),
		)
	frappe.clear_cache(doctype=SETTINGS)


def new_field(old):
	if old == "new_start_level":
		return "signup_start_level"
	for prefix, replacement in PREFIXES.items():
		if old.startswith(prefix):
			return replacement + old[len(prefix) :]
	return None
