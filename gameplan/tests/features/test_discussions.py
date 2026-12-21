# Copyright (c) 2023, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

from datetime import timedelta

import frappe
from frappe.utils import get_datetime

from gameplan.gameplan.doctype.gp_discussion.api import get_discussions, parse_offset
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.tests.base import GameplanTestCase

# The poll boundary belongs to the poll suite; the feed is its second reader, so it
# borrows the same frozen instant rather than inventing one that could drift.
from gameplan.tests.features.test_polls import STOP_INSTANT, frozen_clock
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	grant_guest_access,
)


class DiscussionLifecycleTestCase(GameplanTestCase):
	"""World: a public space in a community both members belong to, holding one
	discussion written by `member`. `guest` is granted the space, so every "a guest
	cannot do this" assertion is about the lifecycle rule, not about access."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)
		grant_guest_access(self.guest, self.space)

	def stored(self):
		"""The discussion as it is in the database, not the in-memory copy under test."""
		return frappe.get_doc("GP Discussion", self.discussion.name)

	def comment_as(self, user, content="A reply"):
		"""Insert a comment as `user`.

		All the bookkeeping under test (participants, last post) keys off the comment's
		`owner`, and only an insert running as that user sets it — hence this rather than
		`create_comment(..., owner=...)`, which rewrites the owner after the side effects
		have already run.
		"""
		with self.as_user(user):
			return frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=self.discussion.name,
				content=content,
			).insert()

	def poll_as(self, user, title="Ship on Friday?"):
		with self.as_user(user):
			return create_poll(title, self.discussion)

	def delete_as(self, doc, user):
		with self.as_user(user):
			frappe.delete_doc(doc.doctype, doc.name)

	def activities(self, action=None):
		filters = {"reference_doctype": "GP Discussion", "reference_name": self.discussion.name}
		if action:
			filters["action"] = action
		return frappe.get_all(
			"GP Activity", filters=filters, fields=["action", "user"], order_by="creation asc"
		)


class TestPinningAndClosing(DiscussionLifecycleTestCase):
	"""Pinning keeps a discussion at the top of a list. Its scope decides which list:
	"Category" (the schema's name for the community) or "Space". Closing a discussion
	stops new posts; anyone who can edit it can reopen it."""

	def act(self, user, method, **kwargs):
		with self.as_user(user):
			getattr(frappe.get_doc("GP Discussion", self.discussion.name), method)(**kwargs)

	def actions(self):
		return [activity.action for activity in self.activities()]

	def test_pinning_and_unpinning(self):
		# Unpinning a discussion that is not pinned does nothing.
		self.act(self.member, "unpin_discussion")
		self.assertEqual(self.activities(), [])

		last_post_at = self.stored().last_post_at
		self.act(self.member, "pin_discussion")
		discussion = self.stored()
		self.assertTrue(discussion.pinned_at)
		self.assertEqual(discussion.pinned_by, self.member.name)
		self.assertEqual(discussion.pin_scope, "Category")
		self.assertEqual(self.activities(), [{"action": "Discussion Pinned", "user": self.member.name}])
		# Pinning must not bump the thread in the feed — that order is about posts.
		self.assertEqual(discussion.last_post_at, last_post_at)

		# Pinning an already pinned discussion changes nothing.
		self.act(self.second_member, "pin_discussion", pin_scope="Space")
		repinned = self.stored()
		self.assertEqual(repinned.pinned_by, self.member.name)
		self.assertEqual(repinned.pinned_at, discussion.pinned_at)
		self.assertEqual(repinned.pin_scope, "Category")
		self.assertEqual(len(self.activities("Discussion Pinned")), 1)

		self.act(self.second_member, "unpin_discussion")
		discussion = self.stored()
		self.assertIsNone(discussion.pinned_at)
		self.assertIsNone(discussion.pinned_by)
		self.assertIsNone(discussion.pin_scope)
		self.assertEqual(self.actions(), ["Discussion Pinned", "Discussion Unpinned"])

		# Any member of the space can pin someone else's discussion, scoped to the space.
		self.act(self.second_member, "pin_discussion", pin_scope="Space")
		discussion = self.stored()
		self.assertEqual(discussion.pinned_by, self.second_member.name)
		self.assertEqual(discussion.pin_scope, "Space")

	def test_closing_and_reopening(self):
		# Reopening an open discussion does nothing.
		self.act(self.member, "reopen_discussion")
		self.assertEqual(self.activities(), [])

		existing = self.comment_as(self.second_member)
		self.act(self.second_member, "close_discussion")
		discussion = self.stored()
		self.assertTrue(discussion.closed_at)
		self.assertEqual(discussion.closed_by, self.second_member.name)
		self.assertEqual(
			self.activities(), [{"action": "Discussion Closed", "user": self.second_member.name}]
		)
		# Closing keeps the comments that are already there.
		self.assertEqual(discussion.comments_count, 1)
		self.assertTrue(frappe.db.exists("GP Comment", existing.name))

		# Closing twice keeps the first close.
		self.act(self.member, "close_discussion")
		closed_again = self.stored()
		self.assertEqual(closed_again.closed_by, self.second_member.name)
		self.assertEqual(closed_again.closed_at, discussion.closed_at)
		self.assertEqual(len(self.activities("Discussion Closed")), 1)

		# A poll is a post in the thread like a comment is, so the same rule applies. The
		# UI hides the whole composer when a discussion is closed, which left this
		# unenforced on the server.
		with self.assertRaises(frappe.ValidationError):
			self.comment_as(self.second_member)
		with self.assertRaisesRegex(frappe.ValidationError, "Cannot add a poll to a closed discussion"):
			self.poll_as(self.second_member)
		self.assertEqual(frappe.db.count("GP Poll", {"discussion": self.discussion.name}), 0)

		self.act(self.member, "reopen_discussion")
		discussion = self.stored()
		self.assertIsNone(discussion.closed_at)
		self.assertIsNone(discussion.closed_by)
		self.assertEqual(self.actions(), ["Discussion Closed", "Discussion Reopened"])

		# The guard only bites while the discussion is closed: a reopened thread takes
		# comments and polls again.
		comment = self.comment_as(self.second_member)
		self.assertEqual(str(self.stored().last_post), str(comment.name))
		poll = self.poll_as(self.second_member)
		self.assertEqual(str(self.stored().last_post), str(poll.name))

	def test_a_guest_cannot_pin_or_close(self):
		for method in ("pin_discussion", "close_discussion"):
			with self.subTest(method), self.assertRaises(frappe.PermissionError):
				self.act(self.guest, method)

		discussion = self.stored()
		self.assertIsNone(discussion.pinned_at)
		self.assertIsNone(discussion.closed_at)


class TestPostBookkeeping(DiscussionLifecycleTestCase):
	"""Three counters follow the posts in a thread (comments and polls alike):

	- `comments_count` is the number of posts.
	- `last_post_*` is what the feed sorts and previews by: the newest post, or the
	discussion itself while nobody has replied.
	- `participants_count` is how many distinct people have posted, counting the author
	of the discussion itself.
	"""

	def assert_counts(self, comments, participants):
		discussion = self.stored()
		self.assertEqual(discussion.comments_count, comments)
		self.assertEqual(discussion.participants_count, participants)

	def assert_last_post_is(self, post, post_type, by):
		discussion = self.stored()
		self.assertEqual(discussion.last_post_type, post_type)
		self.assertEqual(str(discussion.last_post), str(post.name))
		self.assertEqual(discussion.last_post_by, by.name)
		self.assertEqual(get_datetime(discussion.last_post_at), get_datetime(post.creation))

	def assert_is_its_own_last_post(self):
		"""Otherwise the feed keeps sorting and attributing the thread by a reply that
		no longer exists."""
		discussion = self.stored()
		# "no last post" is falsy either way: an unset Select stores "", clearing one
		# stores NULL. What reads these (get_discussions) checks `if not last_post`.
		self.assertFalse(discussion.last_post)
		self.assertFalse(discussion.last_post_type)
		self.assertEqual(discussion.last_post_by, self.member.name)
		self.assertEqual(get_datetime(discussion.last_post_at), get_datetime(discussion.creation))

	def test_a_new_discussion_is_its_own_last_post(self):
		self.assert_counts(comments=0, participants=1)
		discussion = self.stored()
		self.assertFalse(discussion.last_post)
		self.assertFalse(discussion.last_post_type)
		self.assertTrue(discussion.last_post_at)

		# The feed shows the author while nobody has replied.
		with self.as_user(self.member):
			[row] = get_discussions(filters={"project": self.space.name}, limit=20)
		self.assertEqual(row.last_post_by, self.member.name)

	def test_new_posts_update_the_counts_and_the_last_post(self):
		poll = self.poll_as(self.second_member)
		self.assert_counts(comments=1, participants=2)
		self.assert_last_post_is(poll, "GP Poll", self.second_member)

		# The author replying to themselves adds nobody.
		reply = self.comment_as(self.member)
		self.assert_counts(comments=2, participants=2)
		self.assert_last_post_is(reply, "GP Comment", self.member)

		# A guest who comments is a participant; commenting twice counts once.
		self.comment_as(self.guest)
		self.assert_counts(comments=3, participants=3)
		latest = self.comment_as(self.guest, "The last word")
		self.assert_counts(comments=4, participants=3)
		self.assert_last_post_is(latest, "GP Comment", self.guest)

		with self.as_user(self.guest):
			latest.content = "<p>Edited reply</p>"
			latest.save()
		self.assert_counts(comments=4, participants=3)

	def test_deleting_posts_rolls_the_counts_and_the_last_post_back(self):
		first = self.comment_as(self.second_member)
		second = self.comment_as(self.second_member, "Once more")
		latest = self.comment_as(self.member, "The last word")
		self.assert_counts(comments=3, participants=2)

		# Deleting the newest comment falls back to the previous one.
		self.delete_as(latest, self.member)
		self.assert_counts(comments=2, participants=2)
		self.assert_last_post_is(second, "GP Comment", self.second_member)

		# Deleting one of two comments keeps the participant.
		self.delete_as(first, self.second_member)
		self.assert_counts(comments=1, participants=2)

		# Deleting someone's only comment drops them.
		self.delete_as(second, self.second_member)
		self.assert_counts(comments=0, participants=1)
		self.assert_is_its_own_last_post()

		poll = self.poll_as(self.second_member)
		self.delete_as(poll, self.second_member)
		self.assert_counts(comments=0, participants=1)
		self.assert_is_its_own_last_post()


class DiscussionFeedTestCase(GameplanTestCase):
	"""World for `get_discussions`, the query behind every discussion feed.

	One community with two public spaces. `member` joined the first, `second_member`
	joined the second — so every space has a member, and exactly one of them is the
	reader. That asymmetry is deliberate: a feed scoped "by membership" and a feed
	scoped "by *anyone's* membership" only differ when someone else has joined
	somewhere the reader has not.
	"""

	def setUp(self):
		super().setUp()
		self.community = create_community("Feed Co", members=[self.member, self.second_member])
		self.space = create_space("Joined", self.community, members=[self.member])
		self.other_space = create_space("Not joined", self.community, members=[self.second_member])

	def feed(self, user, limit=20, **kwargs):
		"""`get_discussions` as `user`, scoped to this community unless told otherwise."""
		filters = dict(kwargs.pop("filters", None) or {})
		filters.setdefault("team", self.community.name)
		with self.as_user(user):
			return get_discussions(filters=filters, limit=limit, **kwargs)

	def feed_names(self, user, **kwargs):
		return [str(d.name) for d in self.feed(user, **kwargs)]

	def post(self, user, title, space=None, content="<p>Body</p>"):
		"""Start a discussion as `user`.

		Inserted through the session rather than `create_discussion(owner=...)`: both the
		owner and the unread records that get built on insert key off the acting user, and
		rewriting the owner afterwards happens too late for the unread fan-out.
		"""
		return self._insert_as(
			user,
			doctype="GP Discussion",
			title=title,
			project=(space or self.space).name,
			content=content,
		)

	def comment(self, discussion, user, content="<p>A reply</p>"):
		return self._insert_as(
			user,
			doctype="GP Comment",
			reference_doctype="GP Discussion",
			reference_name=discussion.name,
			content=content,
		)

	def _insert_as(self, user, **fields):
		with self.as_user(user):
			return frappe.get_doc(**fields).insert()

	def rows_by_name(self, user, **kwargs):
		return {str(row.name): row for row in self.feed(user, **kwargs)}

	def stamp(self, discussion, last_post_at):
		frappe.db.set_value(
			"GP Discussion", discussion.name, "last_post_at", last_post_at, update_modified=False
		)


class TestDiscussionFeed(DiscussionFeedTestCase):
	def test_paging(self):
		"""`limit` and `start` page the feed; `has_next_page` tells the client whether to
		ask for another page. All three come out of one deliberately over-fetched row."""
		# The enrichment steps run in sequence and hand their result to the next one, so
		# an empty feed is the case where a dropped return value blows up the endpoint.
		self.assertEqual(self.feed(self.member), [])

		names = [str(self.post(self.member, f"Thread {index}").name) for index in range(3)]

		self.assertEqual(len(self.feed(self.member, limit=2)), 2)
		self.assertIs(frappe.response["has_next_page"], True)
		# Exactly `limit` rows left is the case that decides the over-fetch: the extra row
		# is what separates "a full page" from "a full page and then some".
		self.assertEqual(len(self.feed(self.member, limit=3)), 3)
		self.assertIs(frappe.response["has_next_page"], False)

		self.assertEqual(self.feed_names(self.member, limit=2, order_by="name asc"), names[:2])
		self.assertEqual(self.feed_names(self.member, limit=2, start=2, order_by="name asc"), names[2:])

		# `start` is spliced into OFFSET. It used to go there as whatever string the client
		# sent — `start="1); DROP TABLE ..."` landed in the statement verbatim and the
		# database refused the whole query — so anything that is not a non-negative
		# number now means "no offset" rather than a 500.
		for start in ("1); DROP TABLE `tabGP Discussion`; --", -5):
			with self.subTest(start=start):
				self.assertEqual(
					self.feed_names(self.member, limit=2, order_by="name asc", start=start), names[:2]
				)
		# A negative offset is a syntax error on MariaDB but silently equals zero on
		# SQLite, so the query above cannot tell the clamp from its absence there.
		self.assertEqual(parse_offset(-5), 0)

	def test_sorting(self):
		older = self.post(self.member, "Older")
		newer = self.post(self.member, "Newer")
		# Two posts a few microseconds apart would sort correctly by luck; fixed stamps
		# make "newest first" mean something.
		self.stamp(older, "2024-01-01 00:00:00")
		self.stamp(newer, "2024-06-01 00:00:00")
		newest_first = [str(newer.name), str(older.name)]

		self.assertEqual(self.feed_names(self.member), newest_first)
		self.assertEqual(self.feed_names(self.member, order_by="last_post_at asc"), newest_first[::-1])
		# A directionless `order_by` is what raised the original 500. It is a shape
		# Frappe's own query engine accepts and reads as descending
		# (`frappe.database.query.Engine._validate_order_by`), so it keeps that meaning.
		self.assertEqual(self.feed_names(self.member, order_by="last_post_at"), newest_first)

		# The sorts the feed's Select offers, the pinned strip's own sort, and the
		# upper-case spelling frappe-ui's OrderBy type also allows.
		for order_by in (
			"last_post_at desc",
			"last_post_at asc",
			"creation desc",
			"comments_count desc",
			"pinned_at desc",
			"last_post_at DESC",
		):
			with self.subTest(order_by=order_by):
				self.assertEqual(len(self.feed(self.member, order_by=order_by)), 2)

		# Most discussed leads with the busiest thread...
		create_comment(older, content="A reply", owner=self.member)
		self.assertEqual(self.feed_names(self.member, order_by="comments_count desc"), newest_first[::-1])

		# ...and pages through tied threads once each.
		self.post(self.member, "Third")
		self.post(self.member, "Fourth")
		pages = [
			self.feed_names(self.member, limit=1, start=start, order_by="comments_count desc")
			for start in range(4)
		]
		self.assertEqual(len({name for page in pages for name in page}), 4)

	def test_unsafe_filters_and_sorts_are_refused(self):
		"""`filters` and `order_by` reach the query as the client sent them."""
		self.post(self.member, "Ordinary thread")

		# Filter values are escaped by the query builder, so a value with a quote and a
		# tautology in it is a title nobody has, not a clause that widens the feed.
		self.assertEqual(self.feed_names(self.member, filters={"title": "x' OR 1=1 -- "}), [])

		# `feed_type` and `participator` are lifted out of `filters` by key, so a JSON
		# list used to blow up on `.pop()` — an unhandled 500 on a whitelisted endpoint.
		# Straight to the endpoint: `feed()` normalises filters into a dict.
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			get_discussions(filters='["name", "asc"]', limit=20)

		for order_by in (
			"content desc",  # a field the feed does not sort by
			"last_post_at sideways",  # a direction that is not asc or desc
			# Three tokens never burst the old `split(" ", 1)` — maxsplit swept everything
			# after the field into the direction half, so this reached the database as
			# `ORDER BY "last_post_at" desc, name asc`: arbitrary trailing SQL.
			"last_post_at desc, name asc",
		):
			with self.subTest(order_by=order_by), self.assertRaises(frappe.ValidationError):
				self.feed(self.member, order_by=order_by)

	def test_get_discussions_excludes_archived_spaces(self):
		active = self.post(self.member, "Visible discussion")
		archived_space = create_space("Archived Discussion Filter Space", self.community)
		archived = create_discussion("Hidden discussion", archived_space)
		# Creating a discussion bumps the parent Space's `modified` timestamp via
		# discussion hooks, so reload before archiving to avoid a TimestampMismatchError.
		archived_space.reload()
		archived_space.archive()

		names = [str(d.name) for d in get_discussions(filters={"team": self.community.name}, limit=50)]

		self.assertIn(str(active.name), names)
		self.assertNotIn(str(archived.name), names)

	def test_unread_counts_and_the_unread_feed(self):
		"""Every row carries `unread`: how many posts in that thread this reader has not
		seen. It is per-reader, so it must never be assembled from anyone else's records.
		"Unread" is scoped by this reader's own outstanding unread records."""
		theirs = self.post(self.second_member, "New to me")
		mine = self.post(self.member, "Written by me")

		self.assertEqual(self.rows_by_name(self.second_member)[str(theirs.name)].unread, 0)
		self.assertEqual(self.rows_by_name(self.member)[str(theirs.name)].unread, 1)

		self.comment(theirs, self.second_member)
		self.assertEqual(self.rows_by_name(self.member)[str(theirs.name)].unread, 2)

		unread_feed = self.feed_names(self.member, filters={"feed_type": "unread"})
		self.assertIn(str(theirs.name), unread_feed)
		# The reader wrote this one, so only *other* people have unread records for it.
		self.assertNotIn(str(mine.name), unread_feed)

		GPUnreadRecord.mark_discussion_as_read_for_user(str(theirs.name), self.member.name)
		self.assertEqual(self.rows_by_name(self.member)[str(theirs.name)].unread, 0)
		self.assertNotIn(str(theirs.name), self.feed_names(self.member, filters={"feed_type": "unread"}))

	def test_following_and_participating_feeds(self):
		""" "Following" is scoped by the spaces *this* reader joined. "Participating" is
		the threads the reader started or replied to."""
		started = self.post(self.member, "I started this", self.space)
		elsewhere = self.post(self.member, "In a space someone else joined", self.other_space)
		replied_to = self.post(self.second_member, "Someone else started this")
		self.comment(replied_to, self.member)
		untouched = self.post(self.second_member, "Nothing to do with me")
		self.comment(untouched, self.second_member)

		following = self.feed_names(self.member, filters={"feed_type": "following"})
		self.assertIn(str(started.name), following)
		self.assertNotIn(str(elsewhere.name), following)

		participating = self.feed_names(self.member, filters={"feed_type": "participating"})
		self.assertIn(str(started.name), participating)
		self.assertIn(str(replied_to.name), participating)
		self.assertNotIn(str(untouched.name), participating)

		# The default feed is not filtered by participation.
		self.assertIn(str(untouched.name), self.feed_names(self.member))

	def test_rows_carry_their_own_ongoing_polls(self):
		"""Each row carries the polls still open in that thread, so the feed can render a
		vote prompt without a second request."""
		with_poll = self.post(self.member, "Has a poll")
		without_poll = self.post(self.member, "Has no poll")
		with_stopped_poll = self.post(self.member, "Has a stopped poll")
		poll = create_poll("Ship on Friday?", with_poll)
		stopped = create_poll("Ship on Monday?", with_stopped_poll)
		frappe.db.set_value(
			"GP Poll", stopped.name, "stopped_at", "2020-01-01 00:00:00", update_modified=False
		)

		rows = self.rows_by_name(self.member)

		self.assertEqual([str(p.name) for p in rows[str(with_poll.name)].ongoing_polls], [str(poll.name)])
		self.assertEqual(rows[str(without_poll.name)].ongoing_polls, [])
		self.assertEqual(rows[str(with_stopped_poll.name)].ongoing_polls, [])

	def test_the_feed_and_the_ballot_close_at_the_same_instant(self):
		"""The feed and the poll doctype are two readers of one rule, so they have to
		agree microsecond for microsecond: while the feed still offers a poll the ballot
		must still take a vote, and the instant it stops offering it the ballot must
		refuse. They used to disagree at exactly `stopped_at` — the feed hid a poll the
		doctype would happily have recorded a vote on.
		"""
		discussion = self.post(self.member, "Has a poll about to stop")
		poll = create_poll("Ship on Friday?", discussion)
		frappe.db.set_value("GP Poll", poll.name, "stopped_at", STOP_INSTANT, update_modified=False)
		poll.reload()

		with frozen_clock(STOP_INSTANT - timedelta(microseconds=1)):
			[still_open] = self.feed(self.member)
			with self.as_user(self.member):
				poll.submit_vote("Yes")

		with frozen_clock(STOP_INSTANT):
			[now_closed] = self.feed(self.member)
			with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
				poll.submit_vote("No")

		self.assertEqual([str(p.name) for p in still_open.ongoing_polls], [str(poll.name)])
		self.assertEqual(now_closed.ongoing_polls, [])

	def test_rows_preview_the_last_post(self):
		"""Each row carries a one-line preview of the newest post: a comment's text, a
		poll's title, or the discussion's own body while nobody has replied."""
		commented = self.post(self.member, "Commented")
		self.comment(commented, self.second_member, "<p>The latest reply</p>")
		polled = self.post(self.member, "Polled")
		with self.as_user(self.second_member):
			create_poll("Ship on Friday?", polled)
		unanswered = self.post(self.member, "Unanswered", content="<p>The opening post</p>")

		# A reply or poll moved to another discussion stops previewing in its old one.
		destination = self.post(self.second_member, "Destination", space=self.other_space)
		comment_moved_away = self.post(self.member, "Comment moved away")
		moved_comment = self.comment(comment_moved_away, self.member, "<p>Moved reply</p>")
		poll_moved_away = self.post(self.member, "Poll moved away")
		with self.as_user(self.member):
			comment = frappe.get_doc("GP Comment", moved_comment.name)
			comment.reference_name = destination.name
			comment.save()
			poll = frappe.get_doc("GP Poll", create_poll("Moved Poll?", poll_moved_away).name)
			poll.discussion = destination.name
			poll.save()

		rows = self.rows_by_name(self.member, filters={"project": self.space.name})

		self.assertEqual(rows[str(commented.name)].last_comment_content, "The latest reply")
		self.assertEqual(rows[str(polled.name)].last_poll_title, "Ship on Friday?")
		self.assertEqual(rows[str(unanswered.name)].last_comment_content, "The opening post")
		self.assertIsNone(rows[str(comment_moved_away.name)].last_comment_content)
		self.assertIsNone(rows[str(poll_moved_away.name)].last_poll_title)

	def test_a_reply_preview_skips_quotes_unless_the_reply_is_only_a_quote(self):
		answered = self.post(self.member, "Answered")
		self.comment(
			answered,
			self.second_member,
			'<blockquote data-rich-quote-id="q1"><p>What happened last time?</p></blockquote>'
			"<p>It shipped late</p>",
		)
		quoted = self.post(self.member, "Quoted")
		self.comment(quoted, self.second_member, "<blockquote><p>Agreed</p></blockquote>")

		rows = self.rows_by_name(self.member, filters={"project": self.space.name})

		self.assertEqual(rows[str(answered.name)].last_comment_content, "It shipped late")
		self.assertEqual(rows[str(quoted.name)].last_comment_content, "Agreed")
