# Copyright (c) 2022, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe

from gameplan.utils.document import with_stored_document


class ManageMembersMixin:
	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def remove_member(self, user: str):
		for member in self.members:
			if member.user == user:
				self.remove(member)
				self.save()
