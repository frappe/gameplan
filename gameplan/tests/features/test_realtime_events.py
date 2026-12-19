# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Realtime broadcasts Gameplan publishes so open tabs stay in sync.

Gameplan members are Website Users, who do not join Frappe's desk-only site room.
Every event here is asserted at `frappe.realtime.publish_realtime` for its event name,
target room (`user`, `website` room, or document room), `after_commit`, and payload.
"""

from unittest.mock import patch

import frappe

from gameplan.gameplan.doctype.gp_notification.gp_notification import GPNotification
from gameplan.realtime import (
	NOTIFICATION_COUNT_CHANGED,
	UNREAD_COUNTS_CHANGED,
	USERS_CHANGED,
	notify_unread_counts_changed,
	notify_users_changed,
)
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_space, create_task


def events_named(publish_realtime, event):
	return [call for call in publish_realtime.call_args_list if call.args and call.args[0] == event]


class TestRealtimeEvents(GameplanTestCase):
	def notification_for(self, user, read):
		return frappe.get_doc(
			doctype="GP Notification",
			to_user=user.name,
			from_user=self.member.name,
			type="Reaction",
			message="1 person reacted to your post",
			read=read,
		).insert(ignore_permissions=True)

	def test_notification_events_follow_unread_count_changes_for_the_recipient(self):
		# Seed one unread and one read row for second_member, plus an unread row for member
		# to prove counts are scoped per recipient.
		existing = self.notification_for(self.second_member, read=0)
		cleared = self.notification_for(self.second_member, read=1)
		self.notification_for(self.member, read=0)

		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			self.notification_for(self.second_member, read=0)
		[call] = events_named(publish_realtime, NOTIFICATION_COUNT_CHANGED)
		self.assertEqual(call.kwargs.get("user"), self.second_member.name)
		self.assertEqual(call.kwargs.get("message"), {"count": 2})

		# Re-lighting a cleared reaction row moves the count on UPDATE.
		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			cleared.read = 0
			cleared.flags.ignore_permissions = True
			cleared.save()
		[call] = events_named(publish_realtime, NOTIFICATION_COUNT_CHANGED)
		self.assertEqual(call.kwargs.get("user"), self.second_member.name)
		self.assertEqual(call.kwargs.get("message"), {"count": 3})

		# Editing an already-unread row without changing `read` announces nothing.
		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			existing.message = "2 people reacted to your post"
			existing.flags.ignore_permissions = True
			existing.save()
		self.assertEqual(events_named(publish_realtime, NOTIFICATION_COUNT_CHANGED), [])

		# Marking one row read and clearing all rows both announce the remaining count.
		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			existing.read = 1
			existing.flags.ignore_permissions = True
			existing.save()
		[call] = events_named(publish_realtime, NOTIFICATION_COUNT_CHANGED)
		self.assertEqual(call.kwargs.get("user"), self.second_member.name)
		self.assertEqual(call.kwargs.get("message"), {"count": 2})

		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			GPNotification.clear_notifications(user=self.second_member.name)
		[call] = events_named(publish_realtime, NOTIFICATION_COUNT_CHANGED)
		self.assertEqual(call.kwargs.get("user"), self.second_member.name)
		self.assertEqual(call.kwargs.get("message"), {"count": 0})

	def test_user_list_changes_broadcast_to_the_website_room_when_name_or_enabled_moves(self):
		self.restore_users_after_test(self.second_member)
		website_room = frappe.realtime.get_website_room()
		user = frappe.get_doc("User", self.second_member.name)

		def assert_broadcasts(action):
			with patch("frappe.realtime.publish_realtime") as publish_realtime:
				action()
			[call] = events_named(publish_realtime, USERS_CHANGED)
			self.assertEqual(call.kwargs.get("room"), website_room)
			self.assertIsNone(call.kwargs.get("user"))

		assert_broadcasts(notify_users_changed)

		def rename():
			user.first_name = "Renamed"
			user.save(ignore_permissions=True)

		def disable():
			user.enabled = 0
			user.save(ignore_permissions=True)

		def enable():
			user.enabled = 1
			user.save(ignore_permissions=True)

		assert_broadcasts(rename)
		assert_broadcasts(disable)
		assert_broadcasts(enable)

		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			user.bio = "Writes things down"
			user.save(ignore_permissions=True)
		self.assertEqual(events_named(publish_realtime, USERS_CHANGED), [])

	def test_unread_and_user_events_wait_for_commit_and_dedupe_recipients(self):
		users = [self.member.name, self.second_member.name, self.member.name, None, ""]

		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			notify_unread_counts_changed(users)
			notify_users_changed()

		for call in publish_realtime.call_args_list:
			self.assertTrue(call.kwargs.get("after_commit"), f"{call.args[0]} is not after_commit")

		notified = sorted(
			call.kwargs.get("user") for call in events_named(publish_realtime, UNREAD_COUNTS_CHANGED)
		)
		self.assertEqual(notified, sorted([self.member.name, self.second_member.name]))


class TestRealtimeActivity(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.other_space = create_space("Design", self.community)
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)
		self.task = create_task("Ship it", self.space, owner=self.member)

	def capture_activity(self, action):
		with patch("frappe.publish_realtime") as publish_realtime:
			action()
		return [
			call for call in publish_realtime.call_args_list if call.args and call.args[0] == "new_activity"
		]

	def test_discussion_timeline_actions_broadcast_to_the_document_room_after_commit(self):
		def run_as_member(fn):
			with self.as_user(self.member):
				fn(frappe.get_doc("GP Discussion", self.discussion.name))

		actions = [
			("close", "Discussion Closed", lambda d: d.close_discussion()),
			("reopen", "Discussion Reopened", lambda d: d.reopen_discussion()),
			("pin", "Discussion Pinned", lambda d: d.pin_discussion()),
			("unpin", "Discussion Unpinned", lambda d: d.unpin_discussion()),
			(
				"rename",
				"Discussion Title Changed",
				lambda d: (setattr(d, "title", "Renamed thread"), d.save()),
			),
			("move", "Discussion Moved", lambda d: d.move_to_project(self.other_space.name)),
		]

		for label, expected_action, fn in actions:
			with self.subTest(action=label):
				[call] = self.capture_activity(lambda fn=fn: run_as_member(fn))
				self.assertEqual(call.kwargs.get("doctype"), "GP Discussion")
				self.assertEqual(str(call.kwargs.get("docname")), str(self.discussion.name))
				self.assertIsNone(call.kwargs.get("user"))
				self.assertTrue(call.kwargs.get("after_commit"))
				self.assertIsInstance(call.args[1]["reference_name"], str)
				self.assertEqual(
					call.args[1],
					{
						"reference_doctype": "GP Discussion",
						"reference_name": str(self.discussion.name),
						"action": expected_action,
					},
				)

		# An unrelated body edit and an invalid activity action broadcast nothing.
		self.assertEqual(
			self.capture_activity(
				lambda: run_as_member(lambda d: (setattr(d, "content", "<p>Updated</p>"), d.save()))
			),
			[],
		)

		def log_unknown():
			with self.assertRaisesRegex(Exception, "^Invalid action to log activity for this document$"):
				frappe.get_doc("GP Discussion", self.discussion.name).log_activity("Discussion Vaporised")

		self.assertEqual(self.capture_activity(log_unknown), [])

	def test_task_timeline_broadcasts_one_event_per_logged_activity_in_the_task_room(self):
		def change_two_fields():
			with self.as_user(self.member):
				task = frappe.get_doc("GP Task", self.task.name)
				task.status = "In Progress"
				task.priority = "High"
				task.save()

		calls = self.capture_activity(change_two_fields)
		activities = frappe.get_all(
			"GP Activity", filters={"reference_doctype": "GP Task", "reference_name": self.task.name}
		)

		self.assertEqual(len(calls), 2)
		self.assertEqual(len(calls), len(activities))
		for call in calls:
			self.assertEqual(call.kwargs.get("doctype"), "GP Task")
			self.assertEqual(str(call.kwargs.get("docname")), str(self.task.name))
			self.assertEqual(call.args[1]["reference_doctype"], "GP Task")
			self.assertEqual(call.args[1]["reference_name"], str(self.task.name))
