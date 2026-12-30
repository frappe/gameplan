# Copyright (c) 2022, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Notification behaviour.

What creates a GP Notification, who it reaches, and how it gets cleared.

Gameplan has two separate "something happened" channels, and this file only owns the
first one:

- **GP Notification** (the bell + its badge) — someone addressed *you*: a mention, an
  @everyone mention, a rich quote of your words, a reaction on your post.
- **GP Unread Record** (space/discussion unread counts, `features/test_unread.py`) —
  new content in a space you can see, including a plain reply on your own discussion.

So a plain reply does NOT create a notification; it lands in the reply author's
co-members' unread records instead (see
`test_plain_replies_reach_the_owner_through_unread_records_not_the_bell`). The email
digest mirrors the same split: `get_unread_notifications` vs `get_unread_discussions`.
"""

from unittest.mock import patch

import frappe
from frappe.utils import get_fullname

from gameplan.api import mark_all_notifications_as_read, unread_notifications
from gameplan.gameplan.doctype.gp_notification.gp_notification import GPNotification
from gameplan.realtime import NOTIFICATION_COUNT_CHANGED
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	_name,
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_poll,
	create_space,
	grant_guest_access,
)
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
)

THUMBS_UP = "👍"
HEART = "💖"


def mention_html(user, label="Someone", body="Hey"):
	"""The HTML TipTap stores for an @-mention (`_everyone_` for the everyone entry)."""
	email = user if isinstance(user, str) else user.name
	return f'<p>{body} <span data-type="mention" data-id="{email}" data-label="{label}">@{label}</span></p>'


def quote_html(author, quoted="Original words", body="Answering that"):
	"""The HTML the rich-quote extension stores when you reply to someone's selection."""
	email = author if isinstance(author, str) else author.name
	return f'<blockquote data-author="{email}"><p>{quoted}</p></blockquote><p>{body}</p>'


def _make_notification(to_user, **kwargs):
	return frappe.get_doc(doctype="GP Notification", to_user=to_user, type="Mention", **kwargs).insert(
		ignore_permissions=True
	)


def add(emoji):
	return [{"emoji": emoji, "operation": "add"}]


def remove(emoji):
	return [{"emoji": emoji, "operation": "remove"}]


class NotificationTestCase(GameplanTestCase):
	"""Personas plus a community/space both members can reach.

	The site can already hold notifications addressed to these same persona emails (the
	Cypress seed uses them too, and an E2E run leaves its mention behind). So instead of
	wiping the table — which would clear another suite's rows and hide ordering bugs —
	every assertion here is scoped: `notifications_for` ignores rows that predate the
	test, and the count tests assert a delta against the endpoint's starting value.
	"""

	def setUp(self):
		super().setUp()
		self.notifications_before = set(frappe.get_all("GP Notification", pluck="name"))
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)

	def notifications_for(self, user, **filters):
		"""The GP Notification rows this test created for `user`, oldest first."""
		rows = frappe.get_all(
			"GP Notification",
			filters={"to_user": _name(user), **filters},
			fields=[
				"name",
				"type",
				"message",
				"from_user",
				"reacted_by",
				"discussion",
				"comment",
				"poll",
				"task",
				"read",
			],
			order_by="name asc",
		)
		return [row for row in rows if row.name not in self.notifications_before]

	def unread_count(self, user):
		"""What `gameplan.api.unread_notifications` reports for `user` right now."""
		with self.as_user(user):
			return unread_notifications()

	def clear_bell(self, user):
		with self.as_user(user):
			mark_all_notifications_as_read()

	def react(self, doc, user, operations):
		with self.as_user(user):
			frappe.get_doc(doc.doctype, doc.name).react(operations=operations)


class TestMentionNotifications(NotificationTestCase):
	def test_a_mention_notifies_the_mentioned_user_once(self):
		with self.as_user(self.member):
			discussion = create_discussion(
				"Mention thread", self.space, content=mention_html(self.second_member, "Second Member")
			)
			# Editing a post does not duplicate an existing mention.
			discussion.content = mention_html(self.second_member, "Second Member", body="Hey, edited")
			discussion.save()

		[row] = self.notifications_for(self.second_member)
		self.assertEqual(row.type, "Mention")
		self.assertEqual(row.from_user, self.member.name)
		self.assertEqual(str(row.discussion), str(discussion.name))
		self.assertEqual(row.read, 0)
		self.assertIn("mentioned you", row.message)

		# A mention in a reply links the comment and its discussion; the discussion link is
		# what makes the bell row navigable (Notifications.vue).
		with self.as_user(self.second_member):
			comment = create_comment(self.discussion, content=mention_html(self.member, "Member"))
		[row] = self.notifications_for(self.member)
		self.assertEqual(row.from_user, self.second_member.name)
		self.assertEqual(str(row.comment), str(comment.name))
		self.assertEqual(str(row.discussion), str(self.discussion.name))

		# Mentioning yourself creates no notification.
		with self.as_user(self.outsider):
			create_discussion("Self mention", self.space, content=mention_html(self.outsider, "Outsider"))
		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_everyone_mentions_reach_only_the_people_who_can_see_the_space(self):
		"""An @everyone in a private space must not reach the whole site.

		The notification row carries the discussion, and the bell list joins its title,
		so notifying a user who cannot open the space both leaks the title and hands them
		a dead link. A private COMMUNITY confines @everyone even when the space itself is
		public: a General space inside a Member Access community is still invisible to
		non-members (can_view_space falls through to can_view_community), so the batched
		audience resolver has to apply the community check too.
		"""
		private_community = create_community(
			"Black Ops", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member, self.second_member]
		)
		spaces = {
			"general space": self.space,
			"private space": create_space(
				"Secret Plans",
				self.community,
				visibility=VISIBILITY_MEMBER_ACCESS,
				members=[self.member, self.second_member],
			),
			"general space in a private community": create_space("Recon", private_community),
		}
		self.assertEqual(
			spaces["general space in a private community"].visibility,
			VISIBILITY_GENERAL,
			"the space must stay General — the community is the gate",
		)

		for label, space in spaces.items():
			with self.subTest(label):
				self.notifications_before = set(frappe.get_all("GP Notification", pluck="name"))
				with self.as_user(self.member):
					create_discussion(
						"Everyone thread", space, content=mention_html("_everyone_", "Everyone")
					)

				[row] = self.notifications_for(self.second_member)
				self.assertIn("mentioned everyone", row.message)
				self.assertEqual(self.notifications_for(self.member), [])
				outsider_rows = self.notifications_for(self.outsider)
				if label == "general space":
					self.assertEqual(len(outsider_rows), 1)
				else:
					self.assertEqual(outsider_rows, [])

	def test_mentions_respect_who_can_see_the_post(self):
		"""The mention autocomplete offers every active user, not just space members."""
		private_space = create_space(
			"Secret Plans", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		grant_guest_access(self.guest, private_space)
		with self.as_user(self.member):
			discussion = create_discussion(
				"Secret thread",
				private_space,
				content=mention_html(self.outsider, "Outsider") + mention_html(self.guest, "Guest"),
			)
			# Mentioning someone on a personal task does not leak it.
			frappe.get_doc(
				doctype="GP Task",
				title="Private task",
				description=mention_html(self.second_member, "Second Member"),
			).insert()

		self.assertEqual(self.notifications_for(self.outsider), [])
		self.assertEqual(self.notifications_for(self.second_member), [])
		[row] = self.notifications_for(self.guest)
		self.assertEqual(str(row.discussion), str(discussion.name))

	def test_a_rich_quote_notifies_the_quoted_author(self):
		with self.as_user(self.second_member):
			create_comment(self.discussion, content=quote_html(self.member))
		[row] = self.notifications_for(self.member)
		self.assertEqual(row.type, "Rich Quote")
		self.assertIn("quoted you", row.message)

		# A mentioned quoted author is notified only once, as a mention.
		with self.as_user(self.member):
			create_comment(
				self.discussion,
				content=quote_html(self.second_member) + mention_html(self.second_member, "Second Member"),
			)
		[row] = self.notifications_for(self.second_member)
		self.assertEqual(row.type, "Mention")

		# Quoting yourself creates no notification.
		with self.as_user(self.outsider):
			create_comment(self.discussion, content=quote_html(self.outsider))
		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_a_mention_or_quote_of_a_deleted_user_does_not_block_the_post(self):
		"""A mention outlives the account it names, and GP Notification.to_user is a Link.

		Publishing a draft written before the mentioned user was deleted used to fail with
		LinkValidationError, taking the whole discussion insert with it.
		"""
		with self.as_user(self.member):
			discussion = create_discussion(
				"Ghost mention", self.space, content=mention_html("ghost@example.com", "Ghost")
			)
			comment = create_comment(self.discussion, content=quote_html("ghost@example.com"))

		self.assertTrue(frappe.db.exists("GP Discussion", discussion.name))
		self.assertTrue(frappe.db.exists("GP Comment", comment.name))
		self.assertEqual(self.notifications_for("ghost@example.com"), [])

	def test_plain_replies_reach_the_owner_through_unread_records_not_the_bell(self):
		"""Settled product decision: replies are not bell notifications.

		The bell means someone addressed you specifically. Plain replies instead reach
		the discussion owner through GP Unread Record and the digest; notifying on every
		reply would duplicate those unread signals and make the bell unusable on a busy
		thread.
		"""
		with self.as_user(self.second_member):
			comment = create_comment(self.discussion, content="<p>Just replying</p>")

		self.assertEqual(self.notifications_for(self.member), [])
		self.assertTrue(
			frappe.db.exists(
				"GP Unread Record",
				{"user": self.member.name, "comment": comment.name, "is_unread": 1},
			)
		)

		# The owner's own reply notifies nobody.
		with self.as_user(self.member):
			create_comment(self.discussion, content="<p>Following up on my own post</p>")
		self.assertEqual(self.notifications_for(self.member), [])
		self.assertEqual(self.notifications_for(self.second_member), [])


class TestEveryoneMentionQueryCount(NotificationTestCase):
	"""Resolving an @everyone audience must cost a fixed number of queries.

	Asking `can_view_content` once per user costs 2-3 queries each, so an @everyone on
	a 500-member site put ~1,500 synchronous queries inline in the request that created
	the discussion. `gameplan.permissions.users_who_can_view_content` replaced that with
	a handful of set-based reads; without a guard the per-user form can quietly come
	back — it is the obvious way to write this and nothing else fails when it does.

	Only the audience *resolution* is pinned. Writing the notification rows is
	genuinely one insert per recipient and is supposed to scale.
	"""

	# Seven reads, including one batch role query, regardless of audience size:
	# the active-user roster, GP Project (name/team/visibility), the GP Project and
	# GP Team membership rows, GP Guest Access, GP Team.visibility, and Has Role.
	AUDIENCE_QUERY_BUDGET = 7

	def test_everyone_audience_query_count_does_not_grow_with_the_member_list(self):
		discussion = create_discussion("Everyone thread", self.space, owner=self.member)
		doc = frappe.get_doc("GP Discussion", discussion.name)

		# Warm document metadata before measuring the audience queries.
		doc._everyone_audience()
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			small_audience = doc._everyone_audience()
		self.assertEqual(queries.call_count, self.AUDIENCE_QUERY_BUDGET)

		extra_members = [
			create_member(f"everyone_scale_{index}@example.com", f"Scale {index}") for index in range(20)
		]
		community = frappe.get_doc("GP Team", self.community.name)
		for user in extra_members:
			community.append("members", {"user": user.name})
		community.save(ignore_permissions=True)

		doc._everyone_audience()
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			large_audience = doc._everyone_audience()
		self.assertEqual(queries.call_count, self.AUDIENCE_QUERY_BUDGET)

		# The resolver really did answer for 20 more people at the same query cost —
		# otherwise a budget this size could be met by simply returning nothing.
		self.assertEqual(len(large_audience), len(small_audience) + len(extra_members))


class TestReactionNotifications(NotificationTestCase):
	"""A reaction on your post notifies you, one row per post.

	`notify_reactions` runs on every save of the post, reuses one notification row per
	post, and works out what actually changed in the reactions table.
	"""

	def setUp(self):
		super().setUp()
		self.comment = create_comment(self.discussion, owner=self.member)
		self.poll = create_poll("Ship on Friday?", self.discussion, owner=self.member)

	def rows_about(self, post):
		"""The owner's reaction rows for `post`: a reply's or poll's row names it, and the
		thread's own row names neither."""
		field = {"GP Comment": "comment", "GP Poll": "poll"}.get(post.doctype)
		return [
			row
			for row in self.notifications_for(self.member)
			if (str(row[field]) == str(post.name) if field else not (row.comment or row.poll))
		]

	def test_the_message_names_everyone_else_who_reacted(self):
		# Reacting to your own post creates no notification.
		for post in (self.discussion, self.poll):
			self.react(post, self.member, add(THUMBS_UP))
		self.assertEqual(self.notifications_for(self.member), [])

		second, admin = get_fullname(self.second_member.name), get_fullname(self.admin.name)
		for post, noun in ((self.discussion, "post"), (self.comment, "reply"), (self.poll, "poll")):
			with self.subTest(post.doctype):
				self.react(post, self.second_member, add(THUMBS_UP))
				[row] = self.rows_about(post)
				self.assertEqual(row.type, "Reaction")
				# Your own reaction is not counted in the message.
				self.assertEqual(row.message, f"{second} reacted to your {noun}")

				self.react(post, self.admin, add(HEART))
				[row] = self.rows_about(post)
				self.assertEqual(row.message, f"{admin} and {second} reacted to your {noun}")
				self.assertEqual(
					frappe.parse_json(row.reacted_by), [self.admin.name, self.second_member.name]
				)

	def test_only_an_added_reaction_relights_the_bell(self):
		"""A reaction has to leave the post owner's bell unread, every time.

		`read = 0` is not a default that happens to hold — on a reused row it is the only
		thing that raises the badge again for the second, third and tenth reactor after
		the owner has cleared it once. A withdrawal is not news, though: the owner already
		saw that reaction, and re-raising it says "1 person reacted to your post" about a
		reaction that no longer exists. Swapping one emoji for another in a single batch
		(the debounced tap-tap the frontend sends) leaves the table the same size but *is*
		a new reaction, and has to notify.
		"""
		self.clear_bell(self.member)
		self.react(self.discussion, self.second_member, add(THUMBS_UP))
		self.assertEqual(self.unread_count(self.member), 1)

		self.clear_bell(self.member)
		self.react(self.discussion, self.admin, add(HEART))
		[row] = self.notifications_for(self.member)
		self.assertEqual(self.unread_count(self.member), 1)

		self.clear_bell(self.member)
		self.react(self.discussion, self.admin, remove(HEART))
		self.assertEqual(self.unread_count(self.member), 0)
		self.assertEqual(frappe.db.get_value("GP Notification", row.name, "read"), 1)

		self.react(self.discussion, self.second_member, remove(THUMBS_UP) + add(HEART))
		self.assertEqual(self.unread_count(self.member), 1)

		# A save that leaves the reactions alone does not notify, and neither does the
		# owner reacting to their own post once someone else's reaction made a row.
		self.clear_bell(self.member)
		with self.as_user(self.member):
			discussion = frappe.get_doc("GP Discussion", self.discussion.name)
			discussion.title = "Welcome thread (edited)"
			discussion.save()
		self.react(self.discussion, self.member, add(THUMBS_UP))
		self.assertEqual(self.unread_count(self.member), 0)
		self.assertEqual(len(self.notifications_for(self.member)), 1)

	def test_only_relighting_the_bell_tells_the_owners_open_tabs(self):
		def badge_events(reaction, user):
			with patch("frappe.realtime.publish_realtime") as publish_realtime:
				self.react(self.discussion, user, add(reaction))
			return [
				call
				for call in publish_realtime.call_args_list
				if call.args and call.args[0] == NOTIFICATION_COUNT_CHANGED
			]

		self.react(self.discussion, self.second_member, add(THUMBS_UP))
		self.assertEqual(badge_events(HEART, self.admin), [])

		self.clear_bell(self.member)
		[event] = badge_events(HEART, self.second_member)
		self.assertEqual(event.kwargs.get("user"), self.member.name)
		self.assertEqual(event.kwargs.get("message"), {"count": 1})

	def test_modified_is_the_newest_reaction_and_marking_read_keeps_it(self):
		"""The bell sorts and dates rows by `modified`, so it must track news, not reads."""
		self.react(self.discussion, self.second_member, add(THUMBS_UP))
		[row] = self.notifications_for(self.member)
		backdated = "2026-01-01 10:00:00"
		frappe.db.set_value("GP Notification", row.name, "modified", backdated, update_modified=False)

		with self.as_user(self.member):
			notification = frappe.get_doc("GP Notification", row.name)
			notification.read = 1
			notification.save()
		self.assertEqual(str(frappe.db.get_value("GP Notification", row.name, "modified")), backdated)

		self.react(self.discussion, self.second_member, add("🎉"))
		row = frappe.db.get_value("GP Notification", row.name, ["modified", "read"], as_dict=True)
		self.assertGreater(str(row.modified), backdated)
		self.assertEqual(row.read, 0)

	def test_each_post_gets_its_own_row_pointing_at_it(self):
		"""A reaction notification has to name the post that was reacted to.

		The bell renders each row as a link, so the row carries the post in its own link
		field — `comment`, `poll` or `discussion` — and a reply additionally carries the
		thread it lives in. The same fields double as the lookup key for the reused row,
		so a key that is not specific enough would make a reaction on a thread and one on
		a reply inside it land on one row, the second silently overwriting the first —
		whichever order they arrive in.
		"""

		def links(user):
			# Link fields come back as "" or None depending on the backend.
			return {
				tuple(str(row[field]) if row[field] else None for field in ("discussion", "comment", "poll"))
				for row in self.notifications_for(user)
			}

		other_comment = create_comment(self.discussion, content="Second reply", owner=self.member)
		for post in (self.comment, self.discussion, self.poll, other_comment):
			self.react(post, self.second_member, add(THUMBS_UP))

		thread = str(self.discussion.name)
		self.assertEqual(len(self.notifications_for(self.member)), 4)
		self.assertEqual(
			links(self.member),
			{
				(thread, None, None),
				(thread, str(self.comment.name), None),
				(thread, None, str(self.poll.name)),
				(thread, str(other_comment.name), None),
			},
		)

		# The reverse order: the thread's row exists first, and the reply and poll still
		# get rows of their own rather than claiming it.
		discussion = create_discussion("Second thread", self.space, owner=self.second_member)
		comment = create_comment(discussion, owner=self.second_member)
		poll = create_poll("Lunch?", discussion, owner=self.second_member)
		for post in (discussion, comment, poll):
			self.react(post, self.member, add(THUMBS_UP))
		thread = str(discussion.name)
		self.assertEqual(
			links(self.second_member),
			{(thread, None, None), (thread, str(comment.name), None), (thread, None, str(poll.name))},
		)

	def test_a_reaction_does_not_notify_an_author_who_cannot_see_the_post(self):
		private_space = create_space(
			"Secret Plans",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		discussion = create_discussion("Secret thread", private_space, owner=self.member)
		poll = create_poll("Secret poll", discussion, owner=self.outsider)

		self.react(poll, self.second_member, add(THUMBS_UP))

		self.assertEqual(self.notifications_for(self.outsider), [])


class TestNotificationCountAndClearing(NotificationTestCase):
	def test_the_unread_count_is_the_session_users_unread_rows(self):
		with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
			frappe.is_whitelisted(unread_notifications)

		users = (self.member, self.second_member, self.outsider)
		before = {user.name: self.unread_count(user) for user in users}
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, read=1)
		_make_notification(self.second_member.name, read=0)

		# Two of member's three rows are unread and one belongs to member2; the count is
		# per session user and ignores rows already marked read.
		self.assertEqual(self.unread_count(self.member), before[self.member.name] + 2)
		self.assertEqual(self.unread_count(self.second_member), before[self.second_member.name] + 1)
		self.assertEqual(self.unread_count(self.outsider), before[self.outsider.name])

		# A new mention increments the count.
		with self.as_user(self.member):
			create_discussion("Mention thread", self.space, content=mention_html(self.outsider, "Outsider"))
		self.assertEqual(self.unread_count(self.outsider), before[self.outsider.name] + 1)

	def test_mark_all_notifications_as_read_clears_only_the_session_users_rows(self):
		mine = [_make_notification(self.member.name, read=0) for _ in range(2)]
		theirs = _make_notification(self.second_member.name, read=0)

		with self.as_user(self.member):
			mark_all_notifications_as_read()

		# Nothing of member's is left unread, whatever the table held before.
		self.assertEqual(self.unread_count(self.member), 0)
		for row in mine:
			self.assertEqual(frappe.db.get_value("GP Notification", row.name, "read"), 1)
		self.assertEqual(frappe.db.get_value("GP Notification", theirs.name, "read"), 0)

	def test_clear_notifications_marks_only_the_matching_rows_read(self):
		other = create_discussion("Other thread", self.space)
		comment = create_comment(other, content="Unrelated notification")
		poll = create_poll("Clear this poll", other)

		for label, scope, matching, unrelated in (
			(
				"discussion",
				{"discussion": self.discussion.name},
				{"discussion": self.discussion.name},
				{},
			),
			(
				# Autoincrement names must not let an empty link value match everything.
				"discussion with empty links elsewhere",
				{"discussion": self.discussion.name},
				{"discussion": self.discussion.name},
				{"discussion": "", "comment": comment.name},
			),
			("poll", {"poll": poll.name}, {"poll": poll.name}, {"discussion": other.name}),
		):
			with self.subTest(label):
				matching_row = _make_notification(self.second_member.name, read=0, **matching)
				unrelated_row = _make_notification(self.second_member.name, read=0, **unrelated)

				GPNotification.clear_notifications(user=self.second_member.name, **scope)

				self.assertEqual(frappe.db.get_value("GP Notification", matching_row.name, "read"), 1)
				self.assertEqual(frappe.db.get_value("GP Notification", unrelated_row.name, "read"), 0)

	def test_deleting_a_poll_clears_its_notification_link(self):
		poll = create_poll("Delete this poll", self.discussion, owner=self.member)
		notification = _make_notification(self.member.name, poll=poll.name, read=0)

		with self.as_user(self.member):
			frappe.delete_doc("GP Poll", poll.name)

		self.assertIsNone(frappe.db.get_value("GP Notification", notification.name, "poll"))
