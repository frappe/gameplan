# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Per-user state is private to its user.

Four doctypes hold state that belongs to exactly one person:

- **GP Notification** — the bell feed. `to_user` owns the row; `owner` is whoever
  *triggered* it (the mentioner), so ownership and readership differ here.
- **GP Project Visit** — per-user last-visit / "mark all read" watermark for a Space.
- **GP Discussion Visit** — per-user last-visit for a discussion.
- **GP Pinned Project** — the Spaces one user has pinned to their own sidebar, and
  the order they sit in.

All four grant Gameplan Member and Gameplan Guest read, write and (for pins) delete
with `if_owner` unset, so role permissions alone let any signed-in user reach any other
user's row through the generic `/api/v2/document/<doctype>` API. The invariant pinned
here is: you can read, list, write and delete **your own** rows and nobody else's —
while every server-side writer (a mention creating a notification *for* someone,
`track_visit`, `mark_all_as_read`, the unread-record backfill, `GPProject.archive`
clearing the whole site's pins) keeps working, because those run with
`ignore_permissions` and must not be caught by the fix.

The list assertions go through `frappe.qb.get_query(..., ignore_permissions=False)`
because that is literally what `frappe/api/v2.py::document_list` runs. `if_owner` on
the role row would not cover this doctype set at all: for GP Notification the owner is
the sender, not the recipient, and the demo seeder inserts visit and pin rows *for*
another user while running as Administrator.
"""

from unittest.mock import patch

import frappe

from gameplan.api import mark_all_notifications_as_read
from gameplan.gameplan.doctype.gp_notification.gp_notification import GPNotification
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_community,
	create_discussion,
	create_space,
	duplicate_inserts_raise,
)

# doctype -> (field a client might rewrite, the value it tries to write)
WRITES = {
	"GP Notification": ("read", 1),
	"GP Project Visit": ("mark_all_read_at", "2001-01-01 00:00:00"),
	"GP Discussion Visit": ("last_visit", "2000-01-01 00:00:00"),
	"GP Pinned Project": ("order", 99),
}


def list_as_client(doctype, **filters):
	"""Enumerate `doctype` exactly the way `/api/v2/document/<doctype>` does."""
	return frappe.qb.get_query(
		doctype,
		fields=["name"],
		filters=filters,
		ignore_permissions=False,
	).run(pluck="name")


class TestPerUserState(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.discussion = create_discussion("Roadmap", self.space, owner=self.member)

		# Every row below belongs to self.member.
		# Inserted as the second member so `owner` is deliberately NOT `to_user`: this is
		# the real shape of a mention notification, and the reason `if_owner` cannot work.
		with self.as_user(self.second_member):
			notification = frappe.get_doc(
				doctype="GP Notification",
				to_user=self.member.name,
				type="Mention",
				message="Second Member mentioned you",
				discussion=self.discussion.name,
			).insert(ignore_permissions=True)
		self.rows = {
			"GP Notification": notification,
			"GP Project Visit": self.create_project_visit(self.member),
			"GP Discussion Visit": self.create_discussion_visit(self.member),
			"GP Pinned Project": self.pin_as(self.member, self.space),
		}

	def create_project_visit(self, user):
		return frappe.get_doc(
			doctype="GP Project Visit",
			user=user.name,
			project=self.space.name,
			last_visit=frappe.utils.now(),
		).insert(ignore_permissions=True)

	def create_discussion_visit(self, user):
		return frappe.get_doc(
			doctype="GP Discussion Visit",
			user=user.name,
			discussion=self.discussion.name,
			last_visit=frappe.utils.now(),
		).insert(ignore_permissions=True)

	def pin_as(self, user, space):
		"""Pin `space` as `user`.

		`GPPinnedProject.before_insert` stamps `user` with the session user, so who is
		logged in decides whose pin this is — there is no field to pass.
		"""
		with self.as_user(user):
			return frappe.get_doc(doctype="GP Pinned Project", project=space.name).insert(
				ignore_permissions=True
			)

	def stored(self, row, field):
		return frappe.db.get_value(row.doctype, row.name, field)

	def test_owner_reads_lists_writes_and_unpins_their_own_rows(self):
		for doctype, row in self.rows.items():
			field, value = WRITES[doctype]
			with self.subTest(doctype=doctype):
				self.assert_allowed(row, "read", self.member)
				before = self.stored(row, field)
				with self.as_user(self.member):
					self.assertIn(row.name, list_as_client(doctype))
					doc = frappe.get_doc(doctype, row.name)
					doc.set(field, value)
					doc.save()
				self.assertNotEqual(self.stored(row, field), before)

		# Unpinning is a delete through the generic document API; there is no endpoint.
		pin = self.rows["GP Pinned Project"]
		with self.as_user(self.member):
			frappe.delete_doc("GP Pinned Project", pin.name)
		self.assertFalse(frappe.db.exists("GP Pinned Project", pin.name))

	def test_nobody_else_reads_lists_writes_or_deletes_another_users_rows(self):
		# second_member triggered the notification, so they are its `owner`, and it must
		# still stay out of their bell feed.
		for doctype, row in self.rows.items():
			field, value = WRITES[doctype]
			has_permission = frappe.get_attr(frappe.get_hooks("has_permission")[doctype][-1])
			self.assertTrue(frappe.get_hooks("permission_query_conditions").get(doctype))
			# `assertIs` on purpose: a hook that returned `None` would read as "no opinion"
			# to some callers and as a denial to others, hiding a return-none regression.
			self.assertIs(has_permission(row, "read", self.member.name), True)
			for user in (self.second_member, self.outsider, self.guest):
				with self.subTest(doctype=doctype, user=user.name):
					self.assert_not_allowed(row, "read", user)
					self.assertIs(has_permission(row, "read", user.name), False)
					before = self.stored(row, field)
					with self.as_user(user):
						self.assertNotIn(row.name, list_as_client(doctype))
						doc = frappe.get_doc(doctype, row.name)
						doc.set(field, value)
						with self.assertRaises(frappe.PermissionError):
							doc.save()
						with self.assertRaises(frappe.PermissionError):
							frappe.delete_doc(doctype, row.name)
					self.assertEqual(self.stored(row, field), before)
					self.assertTrue(frappe.db.exists(doctype, row.name))

	def test_users_create_rows_only_for_themselves(self):
		forged = {
			"GP Notification": {"to_user": self.member.name, "type": "Mention", "message": "Forged"},
			"GP Project Visit": {
				"user": self.outsider.name,
				"project": self.space.name,
				"last_visit": frappe.utils.now(),
			},
			"GP Discussion Visit": {
				"user": self.outsider.name,
				"discussion": self.discussion.name,
				"last_visit": frappe.utils.now(),
			},
		}
		for doctype, values in forged.items():
			with self.subTest(doctype=doctype):
				with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
					frappe.get_doc(doctype=doctype, **values).insert()

		# The pin create check runs *before* `before_insert`, i.e. before `user` is
		# stamped. A create rule that judged the unstamped row would deny every
		# legitimate pin, so this guards the carve-out in `pinned_project_has_permission`.
		with self.as_user(self.second_member):
			pin = frappe.get_doc(doctype="GP Pinned Project", project=self.space.name).insert()
		self.assertEqual(pin.user, self.second_member.name)

	def test_server_side_writers_still_write_for_the_right_user(self):
		notification = self.rows["GP Notification"]
		with self.as_user(self.member):
			GPNotification.clear_notifications(discussion=self.discussion.name)
		self.assertEqual(self.stored(notification, "read"), 1)

		frappe.db.set_value("GP Notification", notification.name, "read", 0)
		with self.as_user(self.member):
			mark_all_notifications_as_read()
		self.assertEqual(self.stored(notification, "read"), 1)

		mention = (
			f'<p>Hi <span data-type="mention" data-id="{self.second_member.name}" '
			'data-label="Second Member">@Second Member</span></p>'
		)
		with self.as_user(self.member):
			create_discussion("Mentioning", self.space, content=mention)
		self.assertTrue(
			frappe.db.exists("GP Notification", {"to_user": self.second_member.name, "type": "Mention"})
		)

		with self.as_user(self.second_member):
			frappe.get_doc("GP Project", self.space.name).track_visit()
			frappe.get_doc("GP Discussion", self.discussion.name).track_visit()
		space_visit = {"user": self.second_member.name, "project": self.space.name}
		self.assertTrue(frappe.db.exists("GP Project Visit", space_visit))
		self.assertTrue(
			frappe.db.exists(
				"GP Discussion Visit",
				{"user": self.second_member.name, "discussion": self.discussion.name},
			)
		)

		with self.as_user(self.second_member):
			frappe.get_doc("GP Project", self.space.name).mark_all_as_read()
		self.assertIsNotNone(frappe.db.get_value("GP Project Visit", space_visit, "mark_all_read_at"))

		# The unread-record backfill runs as Administrator on behalf of another user.
		now = frappe.utils.now()
		GPUnreadRecord.create_project_visits([self.space.name], self.outsider.name, now, now)
		self.assertTrue(
			frappe.db.exists("GP Project Visit", {"user": self.outsider.name, "project": self.space.name})
		)

	def test_a_repeat_visit_moves_the_existing_visit_forward(self):
		old_last_visit = "2026-01-01 00:00:00"
		visit = frappe.get_doc(
			doctype="GP Discussion Visit",
			user=self.second_member.name,
			discussion=self.discussion.name,
			last_visit=old_last_visit,
		).insert(ignore_permissions=True)

		with self.as_user(self.second_member):
			frappe.get_doc("GP Discussion", self.discussion.name).track_visit()

		self.assertEqual(
			frappe.db.count(
				"GP Discussion Visit",
				{"user": self.second_member.name, "discussion": self.discussion.name},
			),
			1,
		)
		visit.reload()
		self.assertGreater(
			frappe.utils.get_datetime(visit.last_visit),
			frappe.utils.get_datetime(old_last_visit),
		)

	def test_a_first_visit_from_two_tabs_at_once_does_not_fail(self):
		get_value = frappe.db.get_value
		visit_filters = {"user": self.second_member.name, "discussion": str(self.discussion.name)}

		def other_tab_inserts_after_the_check(doctype, *args, **kwargs):
			result = get_value(doctype, *args, **kwargs)
			if doctype == "GP Discussion Visit" and not result:
				frappe.get_doc(
					doctype="GP Discussion Visit", last_visit=frappe.utils.now(), **visit_filters
				).insert(ignore_permissions=True)
			return result

		with self.as_user(self.second_member):
			discussion = frappe.get_doc("GP Discussion", self.discussion.name)
			with (
				patch.object(frappe.db, "get_value", side_effect=other_tab_inserts_after_the_check),
				duplicate_inserts_raise(),
			):
				discussion.track_visit()

		self.assertEqual(frappe.db.count("GP Discussion Visit", visit_filters), 1)
		self.assertEqual(frappe.message_log, [])

	def test_archive_and_delete_cascades_remove_every_users_rows(self):
		# A cascade legitimately removes other people's rows: the parent delete (or
		# archive) is authorised once and its children go with it.
		member_pin = self.rows["GP Pinned Project"]
		other_pin = self.pin_as(self.second_member, self.space)
		with self.as_user(self.admin):
			frappe.get_doc("GP Project", self.space.name).archive()
		self.assertFalse(frappe.db.exists("GP Pinned Project", member_pin.name))
		self.assertFalse(frappe.db.exists("GP Pinned Project", other_pin.name))

		other_space = create_space("Design", self.community)
		pins = [self.pin_as(self.member, other_space), self.pin_as(self.second_member, other_space)]
		with self.as_user(self.admin):
			frappe.delete_doc("GP Project", other_space.name)
		for pin in pins:
			self.assertFalse(frappe.db.exists("GP Pinned Project", pin.name))

		# The discussion owner deletes their thread; the other reader's visit goes too.
		visits = [self.rows["GP Discussion Visit"], self.create_discussion_visit(self.second_member)]
		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", self.discussion.name)
		for visit in visits:
			self.assertFalse(frappe.db.exists("GP Discussion Visit", visit.name))

		with self.as_user(self.admin):
			frappe.delete_doc("GP Project", self.space.name)
		self.assertFalse(frappe.db.exists("GP Project Visit", self.rows["GP Project Visit"].name))
