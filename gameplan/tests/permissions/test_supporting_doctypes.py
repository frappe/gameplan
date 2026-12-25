# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Row rules for the doctypes that support spaces and discussions.

GP Activity, GP Guest Access, GP Search Feedback, GP Followed Project and GP Tag are
written by server code (activity logging, invitations, tag parsing) or belong to one
user. These tests pin who can list and change them through the generic document API.
"""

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

# Doctypes whose fixtures below include a row that `second_member` must not list.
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


def list_as_client(doctype, **filters):
	"""Enumerate `doctype` the way `/api/v2/document/<doctype>` does."""
	return frappe.qb.get_query(doctype, fields=["name"], filters=filters, ignore_permissions=False).run(
		pluck="name"
	)


class SupportingDoctypesTestCase(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member, self.outsider])
		self.private_space = create_space(
			"Board", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		self.discussion = create_discussion("Plans", self.private_space, owner=self.member)


class TestActivity(SupportingDoctypesTestCase):
	def setUp(self):
		super().setUp()
		self.task = create_task("Activity Secret Task", self.private_space, owner=self.member)
		self.retitled = self.discussion.log_activity(
			"Discussion Title Changed", data={"old_title": "Layoffs", "new_title": "Plans"}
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
			lambda: list_as_client("GP Activity"),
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

		# Activity on a personal task follows the task owner. Edited by the global admin,
		# so the activity row's own owner is not the task owner.
		personal = create_task("Activity Personal Task", owner=self.member)
		with self.as_user(self.admin):
			frappe.get_doc("GP Task", personal.name).update({"title": "Personal, renamed"}).save()
		personal_row = frappe.get_last_doc(
			"GP Activity", filters={"reference_doctype": "GP Task", "reference_name": personal.name}
		)
		self.assertNotEqual(personal_row.owner, self.member.name)
		for user, visible in ((self.member, True), (self.second_member, False)):
			with self.subTest(personal_task=user.name):
				self.assert_permission(personal_row, "read", user, visible)
				for lister in listers:
					with self.as_user(user):
						self.assertEqual(str(personal_row.name) in {str(n) for n in lister()}, visible)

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


class TestGuestAccess(SupportingDoctypesTestCase):
	def test_guest_access_is_added_by_invitation_and_removed_by_space_managers(self):
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				doctype="GP Guest Access", user=self.guest.name, project=self.private_space.name
			).insert()

		access = grant_guest_access(self.guest, self.private_space)
		for user, visible in [
			(self.member, True),
			(self.guest, True),
			(self.admin, True),
			(self.second_member, False),
		]:
			with self.subTest(user=user.name), self.as_user(user):
				self.assertEqual(access.name in list_as_client("GP Guest Access"), visible)
			self.assert_permission(access, "read", user, visible)

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("GP Guest Access", access.name)
		with self.as_user(self.member):
			frappe.get_doc("GP Project", self.private_space.name).remove_guest(self.guest.name)
		self.assertFalse(frappe.db.exists("GP Guest Access", access.name))

	def test_deleting_a_guest_removes_their_access(self):
		self.restore_users_after_test(self.guest)
		access = grant_guest_access(self.guest, self.private_space)
		frappe.delete_doc("User", self.guest.name)
		self.assertFalse(frappe.db.exists("GP Guest Access", access.name))


class TestPersonalRows(SupportingDoctypesTestCase):
	def test_search_feedback_belongs_to_whoever_sent_it(self):
		with self.as_user(self.member):
			feedback = frappe.get_doc(
				doctype="GP Search Feedback", helpful="No", query="roadmap", user=self.second_member.name
			).insert()

		self.assertEqual(feedback.user, self.member.name)
		with self.as_user(self.member):
			self.assertIn(feedback.name, list_as_client("GP Search Feedback"))
		with self.as_user(self.second_member):
			self.assertNotIn(feedback.name, list_as_client("GP Search Feedback"))
		self.assert_not_allowed(feedback, "read", self.second_member)
		self.assert_not_allowed(feedback, "write", self.member)

	def test_followed_space_belongs_to_its_user(self):
		with self.as_user(self.member):
			follow = frappe.get_doc(
				doctype="GP Followed Project",
				project=self.private_space.name,
				user=self.second_member.name,
			).insert()

		self.assertEqual(follow.user, self.member.name)
		with self.as_user(self.second_member):
			self.assertNotIn(follow.name, list_as_client("GP Followed Project"))
		self.assert_not_allowed(follow, "delete", self.second_member)
		self.assert_allowed(follow, "delete", self.member)

	def test_tags_come_from_content_not_from_the_api(self):
		tag = frappe.get_doc(doctype="GP Tag", label="supporting-doctypes-tag").insert(
			ignore_permissions=True
		)

		for user in (self.member, self.guest):
			self.assert_allowed(tag, "read", user)
			self.assert_not_allowed(tag, "write", user)
			self.assert_not_allowed(tag, "delete", user)
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc(doctype="GP Tag", label="supporting-doctypes-new-tag").insert()
