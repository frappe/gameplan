# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Discourse-style limits on Gameplan Guests posting in a space only because it is public."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from gameplan.new_user_limits import (
	MAX_DISCUSSIONS_IN_FIRST_DAY,
	MAX_REPLIES_IN_FIRST_DAY,
	POST_FIELDS,
	NewUserLimitError,
)
from gameplan.permissions import GUEST_CREATABLE_DOCTYPES
from gameplan.public_access import PUBLIC_ACCESS_CONFIG_KEY
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_space,
	grant_guest_access,
)
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_PUBLIC

IMAGE = '<img src="/files/a.png">'
EMOJI = '<img data-emoji="" src="/files/party.png" alt="party">'
LINK = '<a href="https://example.org/{n}">link</a>'
FILE = '<a href="/private/files/report.pdf">report.pdf</a>'
MENTION = '<span data-type="mention" data-id="m{n}@example.com" data-label="M{n}">@M{n}</span>'
EVERYONE = '<span data-type="mention" data-id="_everyone_" data-label="everyone">@everyone</span>'


class NewUserLimitsTestCase(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.enterContext(patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}))
		community = create_community("Limits Community", visibility=VISIBILITY_GENERAL)
		self.public_space = create_space("Limits Public", community, visibility=VISIBILITY_PUBLIC)
		self.invited_space = create_space("Limits Invited", community, visibility=VISIBILITY_PUBLIC)
		grant_guest_access(self.guest, self.invited_space)
		self.thread = create_discussion("Limits Thread", self.public_space, owner=self.member)
		self.account_age(hours=1)

	def account_age(self, hours):
		created = now_datetime() - timedelta(hours=hours)
		frappe.db.set_value("User", self.guest.name, "creation", created, update_modified=False)

	def age_doc(self, doc, hours):
		created = now_datetime() - timedelta(hours=hours)
		frappe.db.set_value(doc.doctype, doc.name, "creation", created, update_modified=False)
		return frappe.get_doc(doc.doctype, doc.name)

	def post(self, content="<p>Hello</p>", *, space=None, user=None):
		with self.as_user(user or self.guest.name):
			return frappe.get_doc(
				doctype="GP Discussion",
				title="A post",
				project=(space or self.public_space).name,
				content=content,
			).insert()

	def reply(self, content="<p>Hi</p>", *, user=None):
		with self.as_user(user or self.guest.name):
			return frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=self.thread.name,
				content=content,
			).insert()

	def poll(self):
		with self.as_user(self.guest.name):
			return frappe.get_doc(
				doctype="GP Poll",
				title="A poll",
				discussion=self.thread.name,
				options=[{"title": "Yes"}, {"title": "No"}],
			).insert()


class TestFirstDay(NewUserLimitsTestCase):
	def test_counters_cannot_be_reset_and_backfill_preserves_high_water_mark(self):
		from gameplan.gameplan.doctype.gp_user_profile.patches.backfill_first_day_post_counts import execute

		first = self.post()
		profile = frappe.get_doc("GP User Profile", {"user": self.guest.name})
		with self.as_user(self.guest.name):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("GP User Profile", profile.name)
			with self.assertRaises(frappe.PermissionError):
				profile.first_day_discussions = 0
				profile.save()
		self.assertEqual(frappe.db.get_value("GP User Profile", profile.name, "first_day_discussions"), 1)

		self.post()
		self.reply()
		self.poll()
		frappe.db.set_value(
			"GP User Profile", profile.name, {"first_day_discussions": 0, "first_day_replies": 0}
		)
		execute()
		with self.as_user(self.guest.name):
			frappe.delete_doc(first.doctype, first.name)
		execute()
		counts = frappe.db.get_value(
			"GP User Profile", profile.name, ["first_day_discussions", "first_day_replies"]
		)
		self.assertEqual(tuple(counts), (2, 2))

	def test_first_day_caps_survive_deletions_ignore_refused_posts_and_lift_after_24h(self):
		# Refused post does not spend allowance; deletions do not reset discussion or reply/poll caps.
		with self.assertRaises(NewUserLimitError):
			self.post(IMAGE * 2)
		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY):
			post = self.post()
			with self.as_user(self.guest.name):
				frappe.delete_doc(post.doctype, post.name)
		with self.assertRaises(NewUserLimitError):
			self.post()

		for index in range(MAX_REPLIES_IN_FIRST_DAY):
			item = self.reply() if index % 2 else self.poll()
			with self.as_user(self.guest.name):
				frappe.delete_doc(item.doctype, item.name)
		with self.assertRaises(NewUserLimitError):
			self.reply()
		with self.assertRaises(NewUserLimitError):
			self.poll()

		self.account_age(hours=25)
		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY + 1):
			self.post()


class TestPerPostAndEditWindow(NewUserLimitsTestCase):
	def test_per_post_limits_on_images_links_attachments_mentions_discussions_and_edits(self):
		self.reply(IMAGE + EMOJI + EMOJI)
		self.reply(LINK.format(n=1) + LINK.format(n=2))
		self.reply(MENTION.format(n=1) + MENTION.format(n=2))
		for bad in (
			IMAGE * 2,
			LINK.format(n=1) + LINK.format(n=2) + LINK.format(n=3),
			LINK.format(n=1) + LINK.format(n=2) + '<iframe src="https://www.youtube.com/embed/x"></iframe>',
			FILE,
			'<video src="/files/clip.mp4"></video>',
			MENTION.format(n=1) + MENTION.format(n=2) + MENTION.format(n=3),
			EVERYONE,
		):
			with self.subTest(bad=bad), self.assertRaises(NewUserLimitError):
				self.reply(bad)
		with self.assertRaises(NewUserLimitError):
			self.post(IMAGE * 2)
		comment = self.reply()
		with self.as_user(self.guest.name), self.assertRaises(NewUserLimitError):
			comment.content = IMAGE * 2
			comment.save()

	def test_edit_window_blocks_late_edits_and_tampering_while_keeping_votes_reactions_and_members(self):
		# Own reply editable within 24h, blocked after 24h, and creation cannot be tampered with.
		comment = self.age_doc(self.reply(), hours=23)
		with self.as_user(self.guest.name):
			comment.content = "<p>Fixed a typo</p>"
			comment.save()
		comment = self.age_doc(comment, hours=25)
		stored_creation = comment.creation
		fresh = str(now_datetime())
		for changes in (
			{"content": "<p>Too late</p>"},
			{"creation": fresh, "content": "<p>Too late</p>"},
			{"creation": fresh},
		):
			with self.as_user(self.guest.name), self.assertRaises(NewUserLimitError):
				frappe.get_doc("GP Comment", comment.name).update(changes).save()
		stored = frappe.db.get_value("GP Comment", comment.name, ("creation", "content"), as_dict=True)
		self.assertEqual(stored.creation, stored_creation)
		self.assertNotIn("Too late", stored.content)

		# Reacting, member edits, and poll voting remain allowed past 24h; poll option edits are blocked.
		with self.as_user(self.guest.name):
			reactions = comment.react(operations=[{"emoji": "👍", "operation": "add"}])
		self.assertEqual([r.emoji for r in reactions], ["👍"])
		with self.as_user(self.member.name):
			comment.reload()
			comment.content = "<p>Edited by a member</p>" + IMAGE * 3
			comment.save()
		poll = self.age_doc(self.poll(), hours=25)
		with self.as_user(self.guest.name):
			with self.assertRaises(NewUserLimitError):
				poll.options[0].title = "Changed answer"
				poll.save()
			poll = frappe.get_doc("GP Poll", poll.name)
			poll.submit_vote("Yes")
			poll.submit_vote("No")
			poll.retract_vote()

	def test_exemptions_and_hook_coverage(self):
		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY + 1):
			self.post(IMAGE * 3, space=self.invited_space)
			self.post(IMAGE * 3 + EVERYONE, user=self.member.name)
		self.assertTrue(create_comment(self.thread, content=IMAGE * 3, owner=self.guest).name)

		self.assertEqual(set(POST_FIELDS), GUEST_CREATABLE_DOCTYPES)
		for doctype in GUEST_CREATABLE_DOCTYPES:
			hooks = frappe.get_hooks("doc_events").get(doctype, {}).get("validate", [])
			self.assertIn("gameplan.new_user_limits.check_new_user_limits", hooks)
