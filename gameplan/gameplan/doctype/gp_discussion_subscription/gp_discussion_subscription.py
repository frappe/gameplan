# Copyright (c) 2026, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class GPDiscussionSubscription(Document):
	pass


def on_doctype_update():
	frappe.db.add_unique("GP Discussion Subscription", ["user", "discussion"])
