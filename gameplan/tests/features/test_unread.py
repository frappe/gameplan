# Copyright (c) 2025, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, get_datetime, now, nowdate

from gameplan.gameplan.doctype.gp_unread_record.api import (
	get_participating_unread_count,
	get_unread_count,
	mark_all_as_read_for_team,
)
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.realtime import UNREAD_COUNTS_CHANGED
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_member, create_space
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


def unread_count_events(publish_realtime):
	"""The users told their unread counts changed, in the order they were told.

	Asserts at `frappe.realtime.publish_realtime` — the wire boundary every named publisher
	funnels into — rather than at Gameplan's own helper, so the event name and target room
	that actually ship are covered. Posting also publishes `new_activity`, hence the filter.
	"""
	return [
		call.kwargs.get("user")
		for call in publish_realtime.call_args_list
		if call.args and call.args[0] == UNREAD_COUNTS_CHANGED
	]


def set_last_post_at(discussion, last_post_at):
	# `last_post_at` is auto-set to now() in GP Discussion.before_insert, so override it
	# directly to pin a specific activity time without bumping `modified`.
	frappe.db.set_value("GP Discussion", discussion, "last_post_at", last_post_at, update_modified=False)


def create_unread_record(user, discussion, project):
	return (
		frappe.get_doc(
			{
				"doctype": "GP Unread Record",
				"user": user,
				"discussion": discussion,
				"project": project,
				"is_unread": 1,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def is_unread(record):
	return frappe.db.get_value("GP Unread Record", record, "is_unread")


class TestUnreadWatermarks(GameplanTestCase):
	"""Unread watermarks: mark-all-as-read across a community, and how records realign
	when a discussion moves between spaces.

	The reader is `outsider`: a Gameplan Member in no community, who still sees these
	General spaces. Their records are written directly, so every one is known.
	"""

	def setUp(self):
		super().setUp()
		self.reader = self.outsider
		self.community = create_community("Source Community")
		self.space = create_space("Source Space", self.community)
		self.other_community = create_community("Other Community")
		self.other_space = create_space("Other Space", self.other_community)

	def unread(self, title, space=None, last_post_at=None):
		"""A discussion in `space` with one unread record for the reader."""
		space = space or self.space
		discussion = create_discussion(title, space)
		if last_post_at:
			set_last_post_at(discussion.name, last_post_at)
		return create_unread_record(self.reader.name, discussion.name, space.name)

	def mark_all(self, **kwargs):
		with self.as_user(self.reader):
			return GPUnreadRecord.mark_all_as_read_for_team(self.community.name, self.reader.name, **kwargs)

	def visit(self):
		return frappe.db.get_value(
			"GP Project Visit",
			{"user": self.reader.name, "project": self.space.name},
			["name", "last_visit", "mark_all_read_at"],
			as_dict=True,
		)

	def test_mark_all_as_read_for_team_is_scoped_to_that_community(self):
		# Both are old enough to fall before the cutoff. The dated subquery repeats the
		# project filter (for the (project, last_post_at) index), so an old discussion in
		# another community must not be cleared by this community's mark-all.
		source = self.unread("Source", last_post_at="2026-01-10 09:00:00")
		other = self.unread("Other", self.other_space, last_post_at="2026-01-10 09:00:00")
		old_timestamp = get_datetime("2026-01-01 00:00:00")
		existing_visit = frappe.get_doc(
			doctype="GP Project Visit",
			user=self.reader.name,
			project=self.space.name,
			last_visit=old_timestamp,
			mark_all_read_at=old_timestamp,
		).insert(ignore_permissions=True)

		self.mark_all(before="2026-01-15")
		self.assertEqual(is_unread(source), 0)
		self.assertEqual(is_unread(other), 1)

		later = self.unread("Later")
		projects = self.mark_all()
		self.assertIn(str(self.space.name), projects)
		self.assertNotIn(str(self.other_space.name), projects)
		self.assertEqual(is_unread(later), 0)
		self.assertEqual(is_unread(other), 1)
		# The existing visit is updated rather than duplicated.
		self.assertEqual(
			frappe.db.count("GP Project Visit", {"user": self.reader.name, "project": self.space.name}), 1
		)
		self.assertGreater(
			frappe.db.get_value("GP Project Visit", existing_visit.name, "mark_all_read_at"), old_timestamp
		)

	def test_mark_all_as_read_for_team_before_a_date(self):
		old = self.unread("Old", last_post_at="2026-01-10 09:00:00")
		new = self.unread("New", last_post_at="2026-01-20 09:00:00")
		# `before` is 2026-01-15: a discussion late on that day is included (inclusive),
		# one early on the next day is excluded.
		on_day = self.unread("On day", last_post_at="2026-01-15 23:59:59")
		next_day = self.unread("Next day", last_post_at="2026-01-16 00:00:01")
		# `last_post_at` is invariably set in practice: `before_insert` defaults it to the
		# creation time and the `backfill_null_last_post_at` patch repaired legacy NULL
		# rows. A row forced to NULL (only reachable via a raw write) has no timestamp to
		# place against the cutoff and is intentionally left untouched by a dated mark-all.
		undated = self.unread("Undated")
		frappe.db.set_value(
			"GP Discussion",
			frappe.db.get_value("GP Unread Record", undated, "discussion"),
			"last_post_at",
			None,
			update_modified=False,
		)
		before = "2026-01-15"
		before_action = get_datetime(now())

		projects = self.mark_all(before=before)

		self.assertIn(str(self.space.name), projects)
		self.assertEqual(
			[is_unread(record) for record in (old, on_day, new, next_day, undated)], [0, 0, 1, 1, 1]
		)
		# The watermark is the inclusive end of the `before` day: within that day and
		# strictly below the exclusive cutoff, so the `> watermark` read check matches the
		# `< cutoff` unread query exactly (no midnight-boundary skew).
		visit = self.visit()
		watermark = get_datetime(visit.mark_all_read_at)
		self.assertGreaterEqual(watermark, get_datetime(before))
		self.assertLess(watermark, get_datetime(add_days(before, 1)))
		# `last_visit` reflects the action time (~now), not the cutoff date in the past.
		self.assertGreaterEqual(get_datetime(visit.last_visit), before_action)

		# Without a `before` date everything is marked read up to now, NULL rows included:
		# that path has no cutoff subquery.
		self.mark_all()
		self.assertEqual(is_unread(undated), 0)
		visit = self.visit()
		self.assertGreaterEqual(get_datetime(visit.mark_all_read_at), before_action)
		self.assertGreaterEqual(get_datetime(visit.last_visit), before_action)

		# A later mark "before" an OLDER date must not rewind the watermark, which would
		# resurface discussions read between that date and now.
		self.mark_all(before=before)
		self.assertEqual(get_datetime(self.visit().mark_all_read_at), get_datetime(visit.mark_all_read_at))

	def test_the_endpoint_clamps_and_validates_before(self):
		record = self.unread("Today")

		with self.as_user(self.reader):
			# A malformed cutoff returns a controlled validation error, not a raw 500.
			with self.assertRaises(frappe.exceptions.ValidationError):
				mark_all_as_read_for_team(team=self.community.name, before="not-a-date")

			# The endpoint clamps `before` so a client can't push the watermark into the
			# future (which would mark not-yet-posted discussions read).
			mark_all_as_read_for_team(team=self.community.name, before="2099-01-01")

		# Clamped to today, so today's discussion is read...
		self.assertEqual(is_unread(record), 0)
		# ...and the watermark stays near today rather than jumping to the far future.
		self.assertLess(get_datetime(self.visit().mark_all_read_at), get_datetime(add_days(nowdate(), 2)))

	def test_unread_records_follow_a_discussion_that_moves(self):
		"""Otherwise the count stays attributed to (and stuck in) the old space, where
		mark_all_as_read_for_team on the new space cannot clear it."""
		from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussion

		target = create_space("Target Space", self.community)

		# A record left pointing at the old space, as if the discussion moved after creation.
		discussion = create_discussion("Realigned", target)
		stale = create_unread_record(self.reader.name, discussion.name, self.space.name)
		GPUnreadRecord.update_project_for_discussion(discussion.name, target.name)
		self.assertEqual(frappe.db.get_value("GP Unread Record", stale, "project"), str(target.name))

		discussion = create_discussion("Moved", self.space)
		record = create_unread_record(self.reader.name, discussion.name, self.space.name)
		move_discussion(discussion, target.name)
		self.assertEqual(frappe.db.get_value("GP Unread Record", record, "project"), str(target.name))

	def test_saving_a_discussion_in_place_is_not_a_move(self):
		# The saved copy holds the Space as "12" and link validation sets it to 12. Compared
		# as they are, every save looked like a move: it rewrote the unread records and
		# queued a reindex of every reply.
		discussion = frappe.get_doc("GP Discussion", create_discussion("In place", self.space).name)
		discussion.title = "In place, renamed"

		with (
			patch.object(GPUnreadRecord, "update_project_for_discussion") as update_project,
			patch("gameplan.search_sqlite.frappe.enqueue") as enqueue,
		):
			discussion.save(ignore_permissions=True)

		update_project.assert_not_called()
		methods = [call.args[0] for call in enqueue.call_args_list if call.args]
		self.assertNotIn("gameplan.search_sqlite.reindex_comments", methods)

	def test_unread_records_are_indexed_by_discussion_and_comment(self):
		self.assertTrue(frappe.db.has_index("tabGP Unread Record", "discussion_records"))
		self.assertTrue(frappe.db.has_index("tabGP Unread Record", "comment_records"))

	def test_marking_read_or_unread_tells_that_user_over_realtime(self):
		"""Without this push, another open tab's sidebar/rail unread dot stays stale until
		a manual reload — see the `gameplan:unread_counts_changed` listener in
		frontend/src/data/unreadCount.ts."""
		discussion = create_discussion("Realtime", self.space)
		create_unread_record(self.reader.name, discussion.name, self.space.name)

		for label, action in (
			(
				"read",
				lambda: GPUnreadRecord.mark_discussion_as_read_for_user(discussion.name, self.reader.name),
			),
			(
				"unread",
				lambda: GPUnreadRecord.mark_discussion_as_unread_for_user(discussion.name, self.reader.name),
			),
			("space", lambda: GPUnreadRecord.mark_all_as_read_for_project(self.space.name, self.reader.name)),
			("community", lambda: self.mark_all()),
		):
			with self.subTest(label), patch("frappe.realtime.publish_realtime") as publish_realtime:
				action()
			self.assertEqual(unread_count_events(publish_realtime), [self.reader.name], label)


class TestUnreadRecordLifecycle(GameplanTestCase):
	"""Who gets an unread record, who does not, and what the counters then report.

	The space is private and explicitly membered on purpose: a public space fans the
	records out to every enabled non-guest user on the site (see
	`GPUnreadRecord._get_project_members`), which makes "exactly who got a record"
	impossible to assert. `reader` is a third member: a bystander who never posts.
	"""

	def setUp(self):
		super().setUp()
		self.reader = create_member("unread_reader@example.com", "Unread Reader")
		members = [self.member, self.second_member, self.reader]
		self.community = create_community("Unread Community", members=members)
		self.space = create_space(
			"Unread Space", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=members
		)
		self.space_name = str(self.space.name)

	def post_discussion(self, user, title="Unread thread", space=None):
		"""Insert a discussion AS `user`.

		The fan-out keys off the discussion's `owner`, and only an insert running as that
		user sets it — hence this rather than `create_discussion(..., owner=...)`, which
		rewrites the owner after `after_insert` has already run.
		"""
		with self.as_user(user):
			return frappe.get_doc(
				doctype="GP Discussion", title=title, project=(space or self.space).name, content="Body"
			).insert()

	def post_comment(self, user, discussion, content="A reply"):
		with self.as_user(user):
			return frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=discussion.name,
				content=content,
			).insert()

	def records_for(self, user, discussion):
		return frappe.get_all(
			"GP Unread Record",
			filters={"user": user.name, "discussion": str(discussion.name)},
			fields=["name", "comment", "is_unread"],
			order_by="name asc",
		)

	def unread_count(self, user, space=None):
		space = space or self.space
		return GPUnreadRecord.get_unread_count_for_projects(user.name, [str(space.name)])

	def assert_unread_counts(self, **expected):
		for persona, count in expected.items():
			with self.subTest(persona):
				self.assertEqual(self.unread_count(getattr(self, persona)), {self.space_name: count})

	def test_posting_fans_out_unread_records_to_everyone_but_the_author(self):
		discussion = self.post_discussion(self.member)

		self.assertEqual(self.records_for(self.member, discussion), [])
		self.assertEqual(len(self.records_for(self.second_member, discussion)), 1)
		self.assertEqual(len(self.records_for(self.reader, discussion)), 1)
		# The author has no record, and someone outside the space can never have one.
		self.assert_unread_counts(second_member=1, reader=1, member=0, outsider=0)
		# The endpoint answers for the session user.
		for user, count in ((self.second_member, 1), (self.member, 0)):
			with self.as_user(user):
				self.assertEqual(get_unread_count([self.space_name]), {self.space_name: count})

		comment = self.post_comment(self.second_member, discussion)

		# The author of the thread is unread on the reply, and on nothing else.
		[author_record] = self.records_for(self.member, discussion)
		self.assertEqual(str(author_record.comment), str(comment.name))
		# The commenter keeps only their pre-existing discussion-level record...
		[commenter_record] = self.records_for(self.second_member, discussion)
		self.assertFalse(commenter_record.comment)
		# ...and it is read: GP Comment.update_discussion_meta calls track_visit, so posting
		# is also a read. Everyone else is left unread — on the new comment for the
		# thread's author, and still on the thread itself for the bystander.
		self.assert_unread_counts(second_member=0, member=1, reader=1)

	def test_marking_a_space_as_read(self):
		other_space = create_space(
			"Other Unread Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		discussion = self.post_discussion(self.member)
		self.post_discussion(self.member, "Elsewhere", other_space)

		GPUnreadRecord.mark_all_as_read_for_project(self.space_name, self.second_member.name)
		after_first = self.records_for(self.second_member, discussion)
		self.assertEqual([record.is_unread for record in after_first], [0])

		# Running it again neither resurfaces the record nor adds a second one.
		GPUnreadRecord.mark_all_as_read_for_project(self.space_name, self.second_member.name)
		self.assertEqual(self.records_for(self.second_member, discussion), after_first)

		# It clears only your own records, and only in that space.
		self.assert_unread_counts(second_member=0, reader=1)
		self.assertEqual(self.unread_count(self.second_member, other_space), {str(other_space.name): 1})

	def test_deleting_a_post_removes_its_unread_records(self):
		discussion = self.post_discussion(self.member)
		comment = self.post_comment(self.second_member, discussion)

		with self.as_user(self.second_member):
			frappe.delete_doc("GP Comment", comment.name)
		# The thread author's only record was the one for that comment.
		self.assertEqual(self.records_for(self.member, discussion), [])
		# The commenter's discussion-level record predates the comment and survives it.
		self.assertEqual(len(self.records_for(self.second_member, discussion)), 1)

		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", discussion.name)
		self.assertEqual(self.records_for(self.second_member, discussion), [])
		self.assertEqual(self.records_for(self.reader, discussion), [])
		self.assert_unread_counts(second_member=0, reader=0)

	def test_participating_count_only_counts_unread_threads_you_took_part_in(self):
		def participating(user):
			return GPUnreadRecord.get_participating_unread_count(user.name)

		# Owned but never unread: the author gets no record for their own thread.
		self.post_discussion(self.member, "Mine")
		theirs = self.post_discussion(self.second_member, "Theirs")

		# Unread but not participated in: `member` has a record for `theirs` and has not
		# posted in it.
		self.assertEqual(participating(self.member), 0)

		# Participated in but no longer unread: replying marks the thread read for the
		# replier, so a reply alone cannot make it count.
		self.post_comment(self.member, theirs)
		self.assertEqual(participating(self.member), 0)

		# Both: someone else posts after them.
		self.post_comment(self.second_member, theirs, "Last word")
		self.assertEqual(participating(self.member), 1)
		# `reader` is unread on the same thread but has never posted in it, and nobody
		# outside the space sees it at all.
		self.assertEqual(participating(self.reader), 0)
		self.assertEqual(participating(self.outsider), 0)

		# The endpoint answers for the session user.
		with self.as_user(self.member):
			self.assertEqual(get_participating_unread_count(), 1)
		with self.as_user(self.reader):
			self.assertEqual(get_participating_unread_count(), 0)

	def test_posting_tells_every_recipient_over_realtime(self):
		"""Without this push, a space's unread dot only updates for tabs that happen to
		reload — see the `gameplan:unread_counts_changed` listener in
		frontend/src/data/unreadCount.ts. (The space's implicit Administrator member,
		auto-added by GPProject.before_insert, is also notified here since these fixtures
		are built as Administrator; that's incidental to this test.)"""
		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			discussion = self.post_discussion(self.member)
		notified_users = set(unread_count_events(publish_realtime))
		self.assertTrue({self.second_member.name, self.reader.name} <= notified_users)
		self.assertNotIn(self.member.name, notified_users)

		with patch("frappe.realtime.publish_realtime") as publish_realtime:
			self.post_comment(self.second_member, discussion)
		# The thread author (member) and the reader are notified of the new unread comment;
		# the commenter (second_member) is notified too, but via a different path — posting
		# also runs track_visit(), which marks the thread read for the replier themselves.
		notified_users = set(unread_count_events(publish_realtime))
		self.assertTrue({self.member.name, self.reader.name, self.second_member.name} <= notified_users)
