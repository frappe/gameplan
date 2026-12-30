# Copyright (c) 2022, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from gameplan.utils import get_user_merge_target


class GPDiscussionVisit(Document):
	pass


def on_doctype_update():
	frappe.db.add_index("GP Discussion Visit", ["user", "discussion", "last_visit"])


def after_doctype_insert():
	frappe.db.add_unique("GP Discussion Visit", ["discussion", "user"])


def on_user_merge(doc, method, old: str, new: str, merge: bool = False):
	merge_target = get_user_merge_target(old, new, merge)
	if not merge_target:
		return
	old_visit = frappe.qb.DocType("GP Discussion Visit")
	new_visit = frappe.qb.DocType("GP Discussion Visit").as_("new_visit")
	shared_visits = (
		frappe.qb.from_(old_visit)
		.join(new_visit)
		.on(new_visit.discussion == old_visit.discussion)
		.select(
			old_visit.name.as_("old_name"),
			old_visit.last_visit.as_("old_last_visit"),
			new_visit.name.as_("new_name"),
			new_visit.last_visit.as_("new_last_visit"),
		)
		.where(old_visit.user == old)
		.where(new_visit.user == merge_target)
		.for_update()
		.run(as_dict=True)
	)
	for visit in shared_visits:
		if visit.old_last_visit and (not visit.new_last_visit or visit.old_last_visit > visit.new_last_visit):
			frappe.db.set_value("GP Discussion Visit", visit.new_name, "last_visit", visit.old_last_visit)
		frappe.db.delete("GP Discussion Visit", visit.old_name)
