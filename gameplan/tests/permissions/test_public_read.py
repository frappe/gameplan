# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous reads must agree across role checks, document hooks, lists, and feeds."""

from unittest.mock import patch

import frappe
import frappe.api.v2
from frappe.database.query import Engine

from gameplan import public_lists
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.permissions import users_who_can_view_content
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
	set_owner,
)
from gameplan.tests.fixtures import public_access as switched
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
)

ANONYMOUS = "Guest"


class TestPublicRead(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.public_community = create_community("Public Read Community", visibility=VISIBILITY_GENERAL)
		self.public_space = create_space(
			"Public Read Space", self.public_community, visibility=VISIBILITY_PUBLIC
		)
		self.general_space = create_space("Public Read General Space", self.public_community)
		self.private_space = create_space(
			"Public Read Private Space",
			self.public_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.public_discussion = create_discussion(
			"Public Read Discussion", self.public_space, owner=self.member
		)
		self.public_comment = create_comment(self.public_discussion, owner=self.member)
		self.public_poll = create_poll("Public Read Poll", self.public_discussion, owner=self.member)
		self.hidden = []
		self.task = create_task("Private Task In Public Space", self.public_space, owner=self.member)
		self.task_comment = set_owner(
			frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Task",
				reference_name=self.task.name,
				content="Private task reply",
			).insert(ignore_permissions=True),
			self.member,
		)
		self.hidden += [self.task, self.task_comment]
		for space in (self.general_space, self.private_space):
			discussion = create_discussion(f"Hidden In {space.title}", space, owner=self.member)
			self.hidden += [discussion, create_comment(discussion, owner=self.member)]
		self.public = [self.public_space, self.public_discussion, self.public_comment, self.public_poll]

	def listed_by(self, lister, doctype):
		with self.as_user(ANONYMOUS):
			return {str(name) for name in lister(doctype)}

	def test_documents_follow_the_tier_through_the_role_layer(self):
		with switched(True):
			for doc in [*self.public, self.public_community]:
				self.assert_allowed(doc, "read", ANONYMOUS)
			for doc in [*self.hidden, self.general_space, self.private_space]:
				self.assert_not_allowed(doc, "read", ANONYMOUS)

	def test_every_list_path_shows_public_rows_only(self):
		listers = {
			"frappe.get_list": lambda dt: frappe.get_list(dt, pluck="name", limit_page_length=0),
			"extends.client.get_list": lambda dt: [
				row.name for row in get_client_list(doctype=dt, fields=["name"], limit=0)
			],
			"api/v2 document_list": v2_document_list,
		}
		with switched(True):
			for label, lister in listers.items():
				for doctype in ("GP Discussion", "GP Comment"):
					with self.subTest(path=label, doctype=doctype):
						listed = self.listed_by(lister, doctype)
						public_names = {str(d.name) for d in self.public if d.doctype == doctype}
						hidden_names = {str(d.name) for d in self.hidden if d.doctype == doctype}
						self.assertLessEqual(public_names, listed)
						self.assertFalse(listed & hidden_names)
				with self.subTest(path=label, doctype="GP Project"):
					self.assertEqual(self.listed_by(lister, "GP Project"), {str(self.public_space.name)})

	def test_the_feed_shows_public_discussions_only(self):
		with switched(True), self.as_user(ANONYMOUS):
			feed = {str(row.name) for row in get_discussions(limit=100)}
		self.assertIn(str(self.public_discussion.name), feed)
		self.assertFalse(feed & {str(d.name) for d in self.hidden if d.doctype == "GP Discussion"})

	def test_anonymous_task_replies_are_denied_by_public_lists_and_direct_reads(self):
		with switched(), self.as_user(ANONYMOUS):
			listed = {str(row.name) for row in public_lists.comments(fields=["name"], limit=1000)}
			self.assertIn(str(self.public_comment.name), listed)
			self.assertNotIn(str(self.task_comment.name), listed)
			self.assertEqual(public_lists.comments(filters={"reference_doctype": "GP Task"}), [])
			self.assertEqual(
				str(frappe.api.v2.read_doc("GP Comment", str(self.public_comment.name)).name),
				str(self.public_comment.name),
			)
			with self.assertRaises(frappe.PermissionError):
				frappe.api.v2.read_doc("GP Comment", str(self.task_comment.name))

	def test_signed_in_task_replies_remain_readable(self):
		grant_guest_access(self.guest, self.public_space)
		with switched():
			for user in (self.member, self.guest):
				with self.subTest(user=user.name), self.as_user(user):
					self.assert_allowed(self.task_comment, "read", user)
					self.assertIn(
						str(self.task_comment.name),
						{str(row.name) for row in public_lists.comments(fields=["name"], limit=1000)},
					)

	def test_guests_read_tasks_and_pages_only_in_spaces_they_were_invited_to(self):
		# A self-registered guest holds no grant. The public Space's discussion is theirs to
		# read like anyone's, but its tasks, pages and task replies are not public.
		page = create_page("Private Page In Public Space", self.public_space, owner=self.member)
		activity = self.task.log_activity("Task Value Changed", data={"field": "status"})
		never_public = [self.task, page, self.task_comment, activity]

		def listed(doctype):
			with self.as_user(self.guest):
				return {str(name) for name in frappe.get_list(doctype, pluck="name", limit_page_length=0)}

		with switched(True):
			self.assert_allowed(self.public_discussion, "read", self.guest)
			self.assertIn(str(self.public_discussion.name), listed("GP Discussion"))
			self.assertIn(str(self.public_comment.name), listed("GP Comment"))
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, granted=False):
					self.assert_not_allowed(doc, "read", self.guest)
					self.assertNotIn(str(doc.name), listed(doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [])

			# A System Manager who also holds the Guest role is a global admin and reads it all.
			self.guest.add_roles("System Manager")
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, global_admin=True):
					self.assert_allowed(doc, "read", self.guest)
					self.assertIn(str(doc.name), listed(doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [self.guest.name])
			self.guest.remove_roles("System Manager")

			grant_guest_access(self.guest, self.public_space)
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, granted=True):
					self.assert_allowed(doc, "read", self.guest)
					self.assertIn(str(doc.name), listed(doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [self.guest.name])

	def test_public_lists_apply_framework_permission_conditions(self):
		condition = frappe.qb.DocType("GP Project").name == "missing-space"
		with (
			switched(),
			self.as_user(ANONYMOUS),
			patch.object(Engine, "get_permission_query_conditions", return_value=[condition]),
		):
			self.assertEqual(get_client_list(doctype="GP Project", fields=["name"]), [])

	def test_switched_off_nothing_is_readable(self):
		with switched(False):
			for doc in self.public:
				self.assert_not_allowed(doc, "read", ANONYMOUS)
			with self.as_user(ANONYMOUS):
				self.assertEqual(frappe.get_list("GP Discussion", pluck="name", limit_page_length=0), [])
				self.assertEqual(get_discussions(limit=100), [])

	def test_writing_is_still_refused(self):
		with switched(True), self.as_user(ANONYMOUS):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(
					doctype="GP Comment",
					reference_doctype="GP Discussion",
					reference_name=self.public_discussion.name,
					content="Hello from nobody",
				).insert()
			with self.assertRaises(frappe.PermissionError):
				discussion = frappe.get_doc("GP Discussion", self.public_discussion.name)
				discussion.title = "Defaced"
				discussion.save()


def v2_document_list(doctype):
	"""The /api/v2/document/<doctype> list route, as frappe's REST handler calls it."""
	frappe.form_dict.update({"fields": '["name"]', "limit": 500})
	try:
		return [row["name"] for row in frappe.api.v2.document_list(doctype)]
	finally:
		frappe.form_dict.pop("fields", None)
		frappe.form_dict.pop("limit", None)
