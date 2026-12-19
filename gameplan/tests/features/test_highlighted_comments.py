# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

import frappe
from frappe.utils import cstr

from gameplan.tests.features.test_discussions import DiscussionLifecycleTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_space


class TestHighlightedComments(DiscussionLifecycleTestCase):
	def setUp(self):
		super().setUp()
		self.reply = self.comment_as(self.second_member, "<p>Restart the worker to fix it</p>")

	def highlight(self, user, comment):
		with self.as_user(user):
			frappe.get_doc("GP Discussion", self.discussion.name).highlight_comment(cstr(comment.name))

	def unhighlight(self, user, comment):
		with self.as_user(user):
			frappe.get_doc("GP Discussion", self.discussion.name).unhighlight_comment(cstr(comment.name))

	def highlighted(self):
		return [
			cstr(name)
			for name in frappe.get_all(
				"GP Comment",
				filters={
					"reference_doctype": "GP Discussion",
					"reference_name": self.discussion.name,
					"highlighted_at": ("is", "set"),
				},
				order_by="creation asc",
				pluck="name",
			)
		]

	def highlight_fields(self, comment):
		return frappe.db.get_value(
			"GP Comment", comment.name, ["highlighted_by", "highlighted_at"], as_dict=True
		)

	def assert_not_highlighted(self, comment):
		stored = self.highlight_fields(comment)
		self.assertIsNone(stored.highlighted_by)
		self.assertIsNone(stored.highlighted_at)

	def test_author_highlights_replaces_and_unhighlights_a_reply(self):
		# Unhighlighting a reply that is not highlighted does nothing.
		self.unhighlight(self.member, self.reply)
		self.assertEqual(self.activities(), [])

		self.highlight(self.member, self.reply)
		self.assertEqual(self.highlighted(), [cstr(self.reply.name)])
		stored = self.highlight_fields(self.reply)
		self.assertEqual(stored.highlighted_by, self.member.name)
		self.assertIsNotNone(stored.highlighted_at)
		self.assertEqual(self.activities(), [{"action": "Comment Highlighted", "user": self.member.name}])

		# Highlighting the same reply again changes nothing.
		self.highlight(self.member, self.reply)
		self.assertEqual(len(self.activities("Comment Highlighted")), 1)

		# Highlighting another reply replaces the first.
		other = self.comment_as(self.member, "Another answer")
		self.highlight(self.member, other)
		self.assertEqual(self.highlighted(), [cstr(other.name)])
		self.assertEqual(len(self.activities("Comment Highlighted")), 2)

		self.unhighlight(self.member, other)
		self.assertEqual(self.highlighted(), [])
		self.assertEqual(len(self.activities("Comment Unhighlighted")), 1)

		# Every activity names the reply and its author.
		logged = frappe.get_all(
			"GP Activity",
			filters={"reference_doctype": "GP Discussion", "reference_name": self.discussion.name},
			pluck="data",
		)
		self.assertCountEqual(
			[frappe.parse_json(data) for data in logged],
			[
				{"comment": cstr(self.reply.name), "comment_owner": self.second_member.name},
				{"comment": cstr(other.name), "comment_owner": self.member.name},
				{"comment": cstr(other.name), "comment_owner": self.member.name},
			],
		)

		# Highlighting still works once the discussion is closed.
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", self.discussion.name).close_discussion()
		self.highlight(self.member, self.reply)
		self.assertEqual(self.highlighted(), [cstr(self.reply.name)])

	def test_only_the_discussion_author_can_highlight(self):
		for user in (self.second_member, self.admin):
			with self.subTest(user=user.name), self.assertRaises(frappe.PermissionError):
				self.highlight(user, self.reply)
		self.assertEqual(self.highlighted(), [])

		# The reply's author cannot highlight it through a plain save either.
		with self.as_user(self.second_member):
			doc = frappe.get_doc("GP Comment", self.reply.name)
			doc.highlighted_by = self.second_member.name
			doc.highlighted_at = frappe.utils.now()
			with self.assertRaises(frappe.PermissionError):
				doc.save()
		self.assertEqual(self.highlighted(), [])

		# Nor can a new reply arrive already highlighted, whoever writes it.
		for user in (self.second_member, self.member):
			with self.as_user(user):
				forged = frappe.get_doc(
					doctype="GP Comment",
					reference_doctype="GP Discussion",
					reference_name=self.discussion.name,
					content="Forged answer",
					highlighted_by=self.member.name,
					highlighted_at=frappe.utils.now(),
				).insert()
			self.assert_not_highlighted(forged)

		self.highlight(self.member, self.reply)
		with self.assertRaises(frappe.PermissionError):
			self.unhighlight(self.second_member, self.reply)
		self.assertEqual(self.highlighted(), [cstr(self.reply.name)])

		# The reply's author can still edit a highlighted reply.
		with self.as_user(self.second_member):
			doc = frappe.get_doc("GP Comment", self.reply.name)
			doc.content = "<p>Restart the worker, then clear the cache</p>"
			doc.save()
		self.assertEqual(self.highlighted(), [cstr(self.reply.name)])

		# A community admin may moderate, but highlighting is the author's call.
		community = create_community("Moderated Co", members=[self.member], admins=[self.second_member])
		self.discussion = create_discussion(
			"Moderated thread", create_space("Moderated Space", community), owner=self.member
		)
		moderated_reply = self.comment_as(self.member, "An answer")
		with self.assertRaises(frappe.PermissionError):
			self.highlight(self.second_member, moderated_reply)
		self.assertEqual(self.highlighted(), [])

	def test_a_highlight_belongs_to_one_discussion(self):
		other_discussion = create_discussion("Other thread", self.space, owner=self.member)
		with self.as_user(self.member):
			foreign = frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=other_discussion.name,
				content="Elsewhere",
			).insert()
		with self.assertRaises(frappe.ValidationError):
			self.highlight(self.member, foreign)
		self.assertIsNone(frappe.db.get_value("GP Comment", foreign.name, "highlighted_at"))

		with self.as_user(self.member):
			with self.assertRaises(frappe.FrappeTypeError):
				frappe.get_doc("GP Discussion", self.discussion.name).highlight_comment(["like", "%"])
		self.assertEqual(self.activities(), [])

		# Moving a highlighted reply to another discussion clears its highlight.
		self.highlight(self.member, self.reply)
		with self.as_user(self.second_member):
			doc = frappe.get_doc("GP Comment", self.reply.name)
			doc.reference_name = other_discussion.name
			doc.save()
		self.assert_not_highlighted(self.reply)

	def test_discussion_serializes_its_highlighted_reply(self):
		self.assertIsNone(self.stored().as_dict().highlighted_reply)

		self.highlight(self.member, self.reply)
		with self.as_user(self.second_member):
			reply = self.stored().as_dict().highlighted_reply
		self.assertEqual(reply["name"], cstr(self.reply.name))
		self.assertEqual(reply["owner"], self.second_member.name)
		self.assertEqual(reply["highlighted_by"], self.member.name)
		self.assertIn("Restart the worker", reply["content"])

		# It follows a replacement, and keeps enough text for a few lines.
		long_reply = self.comment_as(self.second_member, "<p>" + "word " * 100 + "</p>")
		self.highlight(self.member, long_reply)
		reply = self.stored().as_dict().highlighted_reply
		self.assertEqual(reply["name"], cstr(long_reply.name))
		self.assertGreater(len(reply["content"]), 200)

		self.delete_as(long_reply, self.second_member)
		self.assertIsNone(self.stored().as_dict().highlighted_reply)
