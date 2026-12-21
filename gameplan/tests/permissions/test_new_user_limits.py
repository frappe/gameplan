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
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_PUBLIC

IMG = '<img src="/files/a.png">'
EMOJI = '<img data-emoji="" src="/files/party.png" alt="party">'
LINK = '<a href="https://example.org/{n}">link</a>'
FILE = '<a href="/private/files/report.pdf">report.pdf</a>'
MENTION = '<span data-type="mention" data-id="m{n}@example.com" data-label="M{n}">@M{n}</span>'
EVERYONE = '<span data-type="mention" data-id="_everyone_" data-label="everyone">@everyone</span>'


class TestNewUserLimits(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.enterContext(patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}))
		comm = fx.create_community("Limits Community", visibility=VISIBILITY_GENERAL)
		self.public_space = fx.create_space("Limits Public", comm, visibility=VISIBILITY_PUBLIC)
		self.invited_space = fx.create_space("Limits Invited", comm, visibility=VISIBILITY_PUBLIC)
		fx.grant_guest_access(self.guest, self.invited_space)
		self.thread = fx.create_discussion("Limits Thread", self.public_space, owner=self.member)
		self.age("User", self.guest.name, 1)

	def age(self, dt, name, hours):
		frappe.db.set_value(
			dt, name, "creation", now_datetime() - timedelta(hours=hours), update_modified=False
		)
		return frappe.get_doc(dt, name)

	def post(self, content="<p>Hello</p>", *, space=None, user=None):
		with self.as_user(user or self.guest.name):
			return frappe.get_doc(
				doctype="GP Discussion",
				title="A post",
				project=(space or self.public_space).name,
				content=content,
			).insert()

	def reply(self, content="<p>Hi</p>"):
		with self.as_user(self.guest.name):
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

	def test_first_day_caps_counters_backfill_and_24h_lift(self):
		from gameplan.gameplan.doctype.gp_user_profile.patches.backfill_first_day_post_counts import execute

		with self.assertRaises(NewUserLimitError):
			self.post(IMG * 2)
		first = self.post()
		profile = frappe.get_doc("GP User Profile", {"user": self.guest.name})
		with self.as_user(self.guest.name):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("GP User Profile", profile.name)
			with self.assertRaises(frappe.PermissionError):
				profile.update({"first_day_discussions": 0}).save()
		self.assertEqual(frappe.db.get_value("GP User Profile", profile.name, "first_day_discussions"), 1)

		second, r1, p1 = self.post(), self.reply(), self.poll()
		frappe.db.set_value(
			"GP User Profile", profile.name, {"first_day_discussions": 0, "first_day_replies": 0}
		)
		execute()
		with self.as_user(self.guest.name):
			frappe.delete_doc(first.doctype, first.name)
		execute()
		self.assertEqual(
			tuple(
				frappe.db.get_value(
					"GP User Profile", profile.name, ["first_day_discussions", "first_day_replies"]
				)
			),
			(2, 2),
		)

		with self.as_user(self.guest.name):
			for item in (second, r1, p1):
				frappe.delete_doc(item.doctype, item.name)
		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY - 2):
			p = self.post()
			with self.as_user(self.guest.name):
				frappe.delete_doc(p.doctype, p.name)
		with self.assertRaises(NewUserLimitError):
			self.post()
		for i in range(MAX_REPLIES_IN_FIRST_DAY - 2):
			item = self.reply() if i % 2 else self.poll()
			with self.as_user(self.guest.name):
				frappe.delete_doc(item.doctype, item.name)
		for fn in (self.reply, self.poll):
			with self.assertRaises(NewUserLimitError):
				fn()
		self.age("User", self.guest.name, 25)
		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY + 1):
			self.post()

	def test_per_post_limits_edit_window_exemptions_and_hooks(self):
		for ok in (
			IMG + EMOJI * 2,
			LINK.format(n=1) + LINK.format(n=2),
			MENTION.format(n=1) + MENTION.format(n=2),
		):
			self.reply(ok)
		for bad in (
			IMG * 2,
			LINK.format(n=1) + LINK.format(n=2) + LINK.format(n=3),
			LINK.format(n=1) + LINK.format(n=2) + '<iframe src="https://www.youtube.com/embed/x"></iframe>',
			FILE,
			'<video src="/files/clip.mp4"></video>',
			MENTION.format(n=1) + MENTION.format(n=2) + MENTION.format(n=3),
			EVERYONE,
		):
			with self.assertRaises(NewUserLimitError):
				self.reply(bad)
		with self.assertRaises(NewUserLimitError):
			self.post(IMG * 2)

		comment = self.age("GP Comment", self.reply().name, 23)
		with self.as_user(self.guest.name):
			with self.assertRaises(NewUserLimitError):
				comment.update({"content": IMG * 2}).save()
			comment.reload()
			comment.update({"content": "<p>Fixed a typo</p>"}).save()

		comment = self.age("GP Comment", comment.name, 25)
		stored_creation, fresh = comment.creation, str(now_datetime())
		for changes in (
			{"content": "<p>Too late</p>"},
			{"creation": fresh, "content": "<p>Too late</p>"},
			{"creation": fresh},
		):
			with self.as_user(self.guest.name), self.assertRaises(NewUserLimitError):
				frappe.get_doc("GP Comment", comment.name).update(changes).save()
		stored = frappe.db.get_value("GP Comment", comment.name, ("creation", "content"), as_dict=True)
		self.assertTrue(stored.creation == stored_creation and "Too late" not in stored.content)
		with self.as_user(self.guest.name):
			self.assertEqual(
				[r.emoji for r in comment.react(operations=[{"emoji": "👍", "operation": "add"}])], ["👍"]
			)
		with self.as_user(self.member.name):
			comment.reload()
			comment.update({"content": "<p>Edited by a member</p>" + IMG * 3}).save()
		poll = self.age("GP Poll", self.poll().name, 25)
		with self.as_user(self.guest.name):
			with self.assertRaises(NewUserLimitError):
				poll.options[0].title = "Changed answer"
				poll.save()
			poll = frappe.get_doc("GP Poll", poll.name)
			poll.submit_vote("Yes")
			poll.submit_vote("No")
			poll.retract_vote()

		for _ in range(MAX_DISCUSSIONS_IN_FIRST_DAY + 1):
			self.post(IMG * 3, space=self.invited_space)
			self.post(IMG * 3 + EVERYONE, user=self.member.name)
		self.assertTrue(fx.create_comment(self.thread, content=IMG * 3, owner=self.guest).name)
		self.assertEqual(set(POST_FIELDS), GUEST_CREATABLE_DOCTYPES)
		for dt in GUEST_CREATABLE_DOCTYPES:
			self.assertIn(
				"gameplan.new_user_limits.check_new_user_limits",
				frappe.get_hooks("doc_events").get(dt, {}).get("validate", []),
			)
