# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Archived spaces freeze content mutations while remaining readable."""

import frappe

from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_page,
	create_space,
	create_task,
)
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS

THUMBS_UP = "\U0001f44d"


def archived_message(action):
	return rf"Space Archived Content Space is archived\. Cannot {action}\."


class TestArchivedSpaces(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community(
			"Archived Content Community",
			members=[self.member, self.second_member],
		)
		self.space = create_space("Archived Content Space", self.community)
		self.page = create_page("Existing Page", self.space, owner=self.member)
		self.task = create_task("Existing Task", self.space, owner=self.member)
		self.discussion = create_discussion("Existing Discussion", self.space, owner=self.member)
		self.comment = create_comment(self.discussion, content="Existing comment", owner=self.member)
		self.space.reload()
		self.space.archive()

	def test_archived_content_stays_readable_and_reactable(self):
		with self.as_user(self.second_member):
			page = frappe.get_doc("GP Page", self.page.name)
			page.check_permission("read")
			self.assertEqual(page.content, "Test content")

			comment = frappe.get_doc("GP Comment", self.comment.name)
			comment.react(operations=[{"emoji": THUMBS_UP, "operation": "add"}])

		self.comment.reload()
		self.assertTrue(
			any(
				reaction.user == self.second_member.name and reaction.emoji == THUMBS_UP
				for reaction in self.comment.get_reactions()
			)
		)

	def test_archived_space_blocks_creating_editing_and_deleting_content(self):
		def new_comment(doctype, name):
			return frappe.get_doc(
				doctype="GP Comment", reference_doctype=doctype, reference_name=name, content="Blocked"
			)

		def edited(doctype, name, field, value):
			doc = frappe.get_doc(doctype, name)
			doc.set(field, value)
			return doc

		attempts = [
			(
				"create page",
				"archived",
				lambda: frappe.get_doc(
					doctype="GP Page", title="Blocked", project=self.space.name, content="<p>No</p>"
				).insert(),
			),
			(
				"edit page",
				archived_message("modify pages"),
				lambda: edited("GP Page", self.page.name, "content", "<p>Blocked edit</p>").save(),
			),
			(
				"delete page",
				archived_message("delete pages"),
				lambda: frappe.delete_doc("GP Page", self.page.name),
			),
			(
				"create task",
				"archived",
				lambda: frappe.get_doc(doctype="GP Task", title="Blocked", project=self.space.name).insert(),
			),
			(
				"edit task",
				"archived",
				lambda: edited("GP Task", self.task.name, "title", "Blocked edit").save(),
			),
			(
				"delete task",
				archived_message("delete tasks"),
				lambda: frappe.delete_doc("GP Task", self.task.name),
			),
			(
				"comment on discussion",
				archived_message("add comments"),
				lambda: new_comment("GP Discussion", self.discussion.name).insert(),
			),
			(
				"comment on task",
				archived_message("add comments"),
				lambda: new_comment("GP Task", self.task.name).insert(),
			),
			(
				"edit comment",
				archived_message("edit comments"),
				lambda: edited("GP Comment", self.comment.name, "content", "Blocked edit").save(),
			),
		]
		for label, message, attempt in attempts:
			with self.subTest(label), self.as_user(self.member):
				with self.assertRaisesRegex(frappe.ValidationError, message):
					attempt()

		# This guard predates the page/task enforcement and does not claim coverage for
		# archived discussion edits or deletes.
		with self.assertRaisesRegex(frappe.ValidationError, "archived"):
			create_discussion("Blocked Discussion", self.space)

		self.assertEqual(frappe.db.get_value("GP Page", self.page.name, "content"), "Test content")
		self.assertEqual(frappe.db.get_value("GP Task", self.task.name, "title"), "Existing Task")
		self.assertEqual(frappe.db.get_value("GP Comment", self.comment.name, "content"), "Existing comment")

		# A private space is frozen the same way.
		private_space = create_space(
			"Archived Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		private_page = create_page("Private Space Page", private_space, owner=self.member)
		private_space.reload()
		private_space.archive()
		with self.as_user(self.member):
			with self.assertRaisesRegex(frappe.ValidationError, "archived"):
				frappe.get_doc(doctype="GP Page", title="Blocked", project=private_space.name).insert()
			with self.assertRaisesRegex(frappe.ValidationError, "archived"):
				edited("GP Page", private_page.name, "content", "<p>Blocked</p>").save()
			with self.assertRaisesRegex(frappe.ValidationError, "archived"):
				frappe.delete_doc("GP Page", private_page.name)

	def test_content_cannot_move_into_or_out_of_an_archived_space(self):
		live_space = create_space("Live Destination", self.community)
		other_live_space = create_space("Other Live Destination", self.community)
		live_page = create_page("Live Page", live_space, owner=self.member)
		live_task = create_task("Live Task", live_space, owner=self.member)

		for doctype, doc, title in (
			("GP Page", self.page, "Existing Page"),
			("GP Task", self.task, "Existing Task"),
		):
			with self.subTest(f"{doctype} out"), self.as_user(self.member):
				moved = frappe.get_doc(doctype, doc.name)
				moved.project = live_space.name
				moved.title = "Escaped and renamed"
				with self.assertRaisesRegex(frappe.ValidationError, "archived"):
					moved.save()
			doc.reload()
			self.assertEqual(doc.project, str(self.space.name))
			self.assertEqual(doc.title, title)

		for doc in (live_page, live_task):
			with self.subTest(f"{doc.doctype} in"), self.as_user(self.member):
				doc.project = self.space.name
				with self.assertRaisesRegex(frappe.ValidationError, "archived"):
					doc.save()
			doc.reload()
			self.assertEqual(doc.project, str(live_space.name))

		# Between live spaces, content still moves freely.
		for doc in (live_page, live_task):
			with self.subTest(f"{doc.doctype} between live spaces"), self.as_user(self.member):
				doc.project = other_live_space.name
				doc.save()
			doc.reload()
			self.assertEqual(doc.project, str(other_live_space.name))

	def test_live_spaces_personal_content_and_unarchiving_allow_editing(self):
		live_discussion = create_discussion(
			"Live Discussion", create_space("Live Comment Space", self.community), owner=self.member
		)
		personal_page = create_page("Personal Page", owner=self.member)
		personal_task = create_task("Personal Task", owner=self.member)
		with self.as_user(self.member):
			self.assertTrue(create_comment(live_discussion, content="Allowed comment").name)
			page = frappe.get_doc("GP Page", personal_page.name)
			page.content = "<p>Personal edit</p>"
			page.save()
			task = frappe.get_doc("GP Task", personal_task.name)
			task.title = "Personal edit"
			task.save()
		self.assertEqual(
			frappe.db.get_value("GP Page", personal_page.name, "content"), "<p>Personal edit</p>"
		)
		self.assertEqual(frappe.db.get_value("GP Task", personal_task.name, "title"), "Personal edit")

		self.space.unarchive()

		with self.as_user(self.member):
			self.assertTrue(create_comment(self.discussion, content="Comment after unarchive").name)
			self.assertTrue(
				frappe.get_doc(
					doctype="GP Page",
					title="Page After Unarchive",
					project=self.space.name,
					content="<p>New page</p>",
				)
				.insert()
				.name
			)
			self.assertTrue(
				frappe.get_doc(doctype="GP Task", title="Task After Unarchive", project=self.space.name)
				.insert()
				.name
			)
			page = frappe.get_doc("GP Page", self.page.name)
			page.content = "<p>Edited after unarchive</p>"
			page.save()
			task = frappe.get_doc("GP Task", self.task.name)
			task.title = "Edited after unarchive"
			task.save()

		self.assertEqual(
			frappe.db.get_value("GP Page", self.page.name, "content"), "<p>Edited after unarchive</p>"
		)
		self.assertEqual(frappe.db.get_value("GP Task", self.task.name, "title"), "Edited after unarchive")

	def test_deleting_an_archived_space_cascades_and_a_missing_space_is_tolerated(self):
		frappe.delete_doc("GP Project", self.space.name)

		self.assertFalse(frappe.db.exists("GP Project", self.space.name))
		self.assertFalse(frappe.db.exists("GP Page", self.page.name))
		self.assertFalse(frappe.db.exists("GP Task", self.task.name))

		# The discussion creation guard must not crash when the space row is gone.
		missing_space = create_space("Deleted Space", self.community)
		frappe.db.delete("GP Project", {"name": missing_space.name})
		frappe.get_doc(
			doctype="GP Discussion",
			title="Orphaned Discussion",
			project=missing_space.name,
			content="Test content",
		).before_insert()
