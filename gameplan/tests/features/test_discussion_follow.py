# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Following a discussion: opt-in reply notifications.

Nobody follows anything until they ask to, so a site that upgrades sees no new rows.
"""

import frappe

from gameplan.tests.features.test_notifications import NotificationTestCase, mention_html
from gameplan.tests.fixtures import create_comment, create_discussion


class TestDiscussionFollow(NotificationTestCase):
	def setUp(self):
		super().setUp()
		with self.as_user(self.member):
			self.discussion = create_discussion("Launch plan", self.space)

	def reply(self, user, content="Sounds good"):
		with self.as_user(user):
			return create_comment(self.discussion, content=content)

	def set_following(self, user, following):
		with self.as_user(user):
			return frappe.get_doc("GP Discussion", self.discussion.name).set_following(following)

	def replies_for(self, user):
		return self.notifications_for(user, type="Comment")

	def test_replies_notify_no_one_by_default(self):
		self.reply(self.member)
		self.reply(self.second_member)
		self.assertEqual(self.replies_for(self.member), [])
		self.assertEqual(self.replies_for(self.second_member), [])

	def test_a_follower_gets_one_row_that_counts_new_replies(self):
		self.assertEqual(self.set_following(self.member, True), {"is_following": True})
		first = self.reply(self.second_member)
		self.reply(self.second_member)
		self.reply(self.member)  # your own reply is not news

		rows = self.replies_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(str(rows[0].comment), str(first.name))
		self.assertEqual(rows[0].message, "2 new replies in Launch plan")

		frappe.db.set_value("GP Notification", rows[0].name, "read", 1)
		self.reply(self.second_member)
		unread = [row for row in self.replies_for(self.member) if not row.read]
		self.assertEqual(len(unread), 1)
		self.assertIn("replied in Launch plan", unread[0].message)

	def test_unfollowing_stops_replies(self):
		self.set_following(self.member, True)
		self.set_following(self.member, False)
		self.reply(self.second_member)
		self.assertEqual(self.replies_for(self.member), [])

	def test_a_mention_is_not_also_a_reply_row(self):
		self.set_following(self.member, True)
		self.reply(self.second_member, content=mention_html(self.member))
		self.assertEqual(self.replies_for(self.member), [])
		self.assertEqual(len(self.notifications_for(self.member, type="Mention")), 1)

	def test_the_profile_setting_follows_what_you_start_or_reply_to(self):
		frappe.db.set_value("GP User Profile", {"user": self.second_member.name}, "follow_discussions", 1)
		self.reply(self.second_member)
		self.reply(self.member)
		self.assertEqual(len(self.replies_for(self.second_member)), 1)

		# An explicit unfollow sticks, even after replying again
		self.set_following(self.second_member, False)
		self.reply(self.second_member)
		frappe.db.delete("GP Notification", {"to_user": self.second_member.name, "type": "Comment"})
		self.reply(self.member)
		self.assertEqual(self.replies_for(self.second_member), [])
