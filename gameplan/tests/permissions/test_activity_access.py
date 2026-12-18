# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Activity access follows parent/owner rules; client list scoping matches frappe.get_list."""

import frappe

from gameplan.extends.client import get_list as get_client_list
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_page,
	create_poll,
	create_space,
	create_task,
	grant_guest_access,
)
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS

FIXTURE_HIDDEN_DOCTYPES = {
	"GP Activity",
	"GP Bookmark",
	"GP Comment",
	"GP Discussion",
	"GP Discussion Visit",
	"GP Draft",
	"GP Notification",
	"GP Page",
	"GP Poll",
	"GP Task",
}


class TestActivityAndClientListScoping(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Activity Community", members=[self.member, self.second_member])
		self.private_space = create_space(
			"Activity Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.discussion = create_discussion("Activity Secret Plans", self.private_space, owner=self.member)
		self.task = create_task("Activity Secret Task", self.private_space, owner=self.member)
		self.retitled = self.discussion.log_activity(
			"Discussion Title Changed", data={"old_title": "Layoffs", "new_title": "Activity Secret Plans"}
		)
		self.moved = self.discussion.log_activity(
			"Discussion Moved", data={"old_project": "1", "new_project": "2"}
		)
		self.task_change = self.task.log_activity("Task Value Changed", data={"field": "status"})
		self.private_rows = {str(r.name) for r in (self.retitled, self.moved, self.task_change)}

	def listed(self, user, lister):
		with self.as_user(user):
			return {str(name) for name in lister()} & self.private_rows

	def test_activity_reads_writes_and_cascade_follow_parent_and_admin_rules(self):
		listers = (
			lambda: frappe.get_list("GP Activity", pluck="name", limit_page_length=0),
			lambda: [r.name for r in get_client_list(doctype="GP Activity", fields=["name"], limit=500)],
		)
		for lister in listers:
			self.assertEqual(self.listed(self.second_member, lister), set())
			self.assertEqual(self.listed(self.guest, lister), set())
			self.assertEqual(self.listed(self.member, lister), self.private_rows)
		for row in (self.retitled, self.moved, self.task_change):
			self.assert_not_allowed(row, "read", self.second_member)
			self.assert_not_allowed(row, "read", self.guest)
		self.assert_allowed(self.retitled, "read", self.member)
		self.assertEqual(self.listed(self.admin, listers[0]), self.private_rows)

		# Personal task activity is owner-only.
		personal = create_task("Activity Personal Task", owner=self.member)
		personal_row = personal.log_activity("Task Value Changed", data={"field": "status"})
		self.assert_allowed(personal_row, "read", self.member)
		self.assert_not_allowed(personal_row, "read", self.second_member)
		with self.as_user(self.member):
			self.assertIn(personal_row.name, listers[0]())
		with self.as_user(self.second_member):
			self.assertNotIn(personal_row.name, listers[0]())

		# Granted guest sees private space activity.
		grant_guest_access(self.guest, self.private_space)
		self.assertEqual(self.listed(self.guest, listers[0]), self.private_rows)
		self.assert_allowed(self.moved, "read", self.guest)

		# Non-admins cannot create, edit, or delete activity directly.
		for user in (self.member, self.second_member, self.guest):
			with self.subTest(write_denied=user.name):
				with self.as_user(user), self.assertRaises(frappe.PermissionError):
					frappe.get_doc(
						doctype="GP Activity",
						reference_doctype="GP Discussion",
						reference_name=self.discussion.name,
						action="Discussion Closed",
						user=user.name,
					).insert()
				with self.as_user(user), self.assertRaises(frappe.PermissionError):
					row = frappe.get_doc("GP Activity", self.retitled.name)
					row.action = "Discussion Reopened"
					row.save()
		for user in (self.member, self.second_member):
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("GP Activity", self.retitled.name)
		self.assertTrue(frappe.db.exists("GP Activity", self.retitled.name))

		# Server logs activity on actions, and deleting the discussion cascades its activity.
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", self.discussion.name).close_discussion()
		self.assertTrue(
			frappe.db.exists(
				"GP Activity",
				{
					"reference_name": str(self.discussion.name),
					"action": "Discussion Closed",
					"user": self.member.name,
				},
			)
		)
		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", self.discussion.name)
		self.assertFalse(frappe.db.exists("GP Activity", self.retitled.name))
		self.assertFalse(frappe.db.exists("GP Activity", self.moved.name))

	def test_every_row_scoped_doctype_is_scoped_on_the_client_list_too(self):
		create_comment(self.discussion, owner=self.member)
		create_poll("Scoping Poll", self.discussion, owner=self.member)
		create_page("Scoping Page", self.private_space, owner=self.member)
		frappe.get_doc(
			doctype="GP Notification",
			from_user=self.second_member.name,
			to_user=self.member.name,
			type="Mention",
			message="Scoping notification",
			discussion=self.discussion.name,
			project=self.private_space.name,
		).insert(ignore_permissions=True)
		with self.as_user(self.member):
			frappe.get_doc(
				doctype="GP Draft", title="Scoping Draft", content="body", type="Discussion", mode="New"
			).insert()
			disc = frappe.get_doc("GP Discussion", self.discussion.name)
			disc.add_bookmark()
			disc.track_visit()

		gp_doctypes = set(
			frappe.get_all("DocType", filters={"module": "Gameplan", "istable": 0}, pluck="name")
		)
		doctypes = sorted(frappe.get_hooks("permission_query_conditions", {}).keys() & gp_doctypes)
		self.assertLessEqual(FIXTURE_HIDDEN_DOCTYPES, set(doctypes))
		for doctype in FIXTURE_HIDDEN_DOCTYPES:
			with self.subTest(fixture=doctype):
				everything = set(frappe.get_all(doctype, pluck="name"))
				with self.as_user(self.second_member):
					visible = set(frappe.get_list(doctype, pluck="name", limit_page_length=0))
				self.assertTrue(everything - visible, f"{doctype}: fixtures hide nothing")
		for doctype in doctypes:
			with self.subTest(doctype=doctype), self.as_user(self.second_member):
				allowed = {str(n) for n in frappe.get_list(doctype, pluck="name", limit_page_length=0)}
				try:
					listed = {str(r.name) for r in get_client_list(doctype=doctype, fields=["name"], limit=0)}
				except frappe.PermissionError:
					continue
				self.assertLessEqual(listed, allowed)
