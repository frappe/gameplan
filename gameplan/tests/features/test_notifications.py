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
`test_plain_reply_reaches_the_owner_through_unread_records_not_the_bell`). The email
digest mirrors the same split: `get_unread_notifications` vs `get_unread_discussions`.
"""

from unittest.mock import patch

import frappe
from frappe.utils import get_fullname

from gameplan.api import mark_all_notifications_as_read, unread_notifications
from gameplan.gameplan.doctype.gp_notification.gp_notification import GPNotification
from gameplan.realtime import unread_notification_count
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	_name,
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_poll,
	create_space,
	create_user,
	grant_guest_access,
)
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
)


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

	def notifications_for(self, user, **filters):
		"""The GP Notification rows this test created for `user`."""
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
		)
		return [row for row in rows if row.name not in self.notifications_before]

	def unread_count(self, user):
		"""What `gameplan.api.unread_notifications` reports for `user` right now."""
		with self.as_user(user):
			return unread_notifications()


class TestMentionNotifications(NotificationTestCase):
	def test_mention_in_a_discussion_notifies_the_mentioned_user(self):
		with self.as_user(self.member):
			discussion = create_discussion(
				"Mention thread", self.space, content=mention_html(self.second_member, "Second Member")
			)

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Mention")
		self.assertEqual(rows[0].from_user, self.member.name)
		self.assertEqual(str(rows[0].discussion), str(discussion.name))
		self.assertEqual(rows[0].read, 0)
		self.assertIn("mentioned you", rows[0].message)

	def test_mention_in_a_comment_notifies_the_mentioned_user_and_links_the_discussion(self):
		discussion = create_discussion("Plain thread", self.space, owner=self.member)
		with self.as_user(self.member):
			comment = create_comment(discussion, content=mention_html(self.second_member, "Second Member"))

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(str(rows[0].comment), str(comment.name))
		# The discussion link is what makes the bell row navigable (Notifications.vue).
		self.assertEqual(str(rows[0].discussion), str(discussion.name))

	def test_mentioning_yourself_creates_no_notification(self):
		with self.as_user(self.member):
			create_discussion("Self mention", self.space, content=mention_html(self.member, "Member"))

		self.assertEqual(self.notifications_for(self.member), [])

	def test_editing_a_post_does_not_duplicate_an_existing_mention(self):
		with self.as_user(self.member):
			discussion = create_discussion(
				"Mention thread", self.space, content=mention_html(self.second_member, "Second Member")
			)
			discussion.content = mention_html(self.second_member, "Second Member", body="Hey, edited")
			discussion.save()

		self.assertEqual(len(self.notifications_for(self.second_member)), 1)

	def test_everyone_mention_notifies_the_other_members_but_not_the_author(self):
		space = create_space("Joined", self.community, members=[self.member, self.second_member])
		with self.as_user(self.member):
			create_discussion("Everyone thread", space, content=mention_html("_everyone_", "Everyone"))

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertIn("mentioned everyone", rows[0].message)
		self.assertEqual(self.notifications_for(self.member), [])

	def test_everyone_mention_writes_in_chunks_and_never_twice(self):
		third = create_member("everyone-third@example.com", "Third Member")
		space = create_space("Joined", self.community, members=[self.member, self.second_member, third])
		with self.as_user(self.member), patch("gameplan.mixins.mentions.EVERYONE_CHUNK", 1):
			discussion = create_discussion(
				"Everyone thread", space, content=mention_html("_everyone_", "Everyone")
			)
			discussion.content = mention_html("_everyone_", "Everyone", body="Hey, edited")
			discussion.save()

		self.assertEqual(len(self.notifications_for(self.second_member)), 1)
		self.assertEqual(len(self.notifications_for(third)), 1)
		self.assertEqual(unread_notification_count(third.name), 1)

	def test_everyone_mention_skips_people_who_have_not_joined_the_space(self):
		space = create_space("Joined", self.community, members=[self.member])
		with self.as_user(self.member):
			create_discussion("Everyone thread", space, content=mention_html("_everyone_", "Everyone"))

		self.assertEqual(self.notifications_for(self.second_member), [])

	def test_everyone_mention_skips_guests_and_users_without_a_gameplan_role(self):
		roleless = create_user("everyone-roleless@example.com", "Roleless")
		space = create_space("Joined", self.community, members=[self.member, self.second_member, roleless])
		grant_guest_access(self.guest, space)
		with self.as_user(self.member):
			create_discussion("Everyone thread", space, content=mention_html("_everyone_", "Everyone"))

		self.assertEqual(len(self.notifications_for(self.second_member)), 1)
		self.assertEqual(self.notifications_for(self.guest), [])
		self.assertEqual(self.notifications_for(roleless), [])

	def test_everyone_mention_skips_users_who_cannot_see_the_space(self):
		"""An @everyone in a private space must not reach the whole site.

		The notification row carries the discussion, and the bell list joins its title,
		so notifying a user who cannot open the space both leaks the title and hands
		them a dead link.
		"""
		private_space = create_space(
			"Secret Plans",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		with self.as_user(self.member):
			create_discussion(
				"Everyone thread", private_space, content=mention_html("_everyone_", "Everyone")
			)

		self.assertEqual(len(self.notifications_for(self.second_member)), 1)
		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_everyone_mention_in_a_private_community_reaches_only_that_community(self):
		"""A private COMMUNITY confines @everyone even when the space itself is public.

		The space's own tier is only half the rule: a General space inside a Member Access
		community is still invisible to non-members (can_view_space falls through to
		can_view_community), so the batched audience resolver has to apply the community
		check too. Everything else here exercises a private space, which short-circuits
		before that branch is ever reached.
		"""
		private_community = create_community(
			"Black Ops", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member, self.second_member]
		)
		space = create_space(
			"Recon", private_community, members=[self.member, self.second_member, self.outsider]
		)
		self.assertEqual(
			space.visibility, VISIBILITY_GENERAL, "the space must stay General — the community is the gate"
		)

		with self.as_user(self.member):
			create_discussion("Everyone thread", space, content=mention_html("_everyone_", "Everyone"))

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertIn("mentioned everyone", rows[0].message)
		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_mentioning_a_user_who_cannot_see_the_space_creates_no_notification(self):
		"""The mention autocomplete offers every active user, not just space members."""
		private_space = create_space(
			"Secret Plans", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		with self.as_user(self.member):
			create_discussion("Secret thread", private_space, content=mention_html(self.outsider, "Outsider"))

		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_mentioning_a_granted_guest_notifies_them(self):
		private_space = create_space(
			"Guest Plans", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		grant_guest_access(self.guest, private_space)
		with self.as_user(self.member):
			discussion = create_discussion(
				"Guest thread",
				private_space,
				content=mention_html(self.guest, "Guest"),
			)

		rows = self.notifications_for(self.guest)
		self.assertEqual(len(rows), 1)
		self.assertEqual(str(rows[0].discussion), str(discussion.name))

	def test_mentioning_someone_on_a_personal_task_does_not_leak_it(self):
		with self.as_user(self.member):
			frappe.get_doc(
				doctype="GP Task",
				title="Private task",
				description=mention_html(self.second_member, "Second Member"),
			).insert()

		self.assertEqual(self.notifications_for(self.second_member), [])

	def test_rich_quote_notifies_the_quoted_author(self):
		discussion = create_discussion("Plain thread", self.space, owner=self.second_member)
		with self.as_user(self.member):
			create_comment(discussion, content=quote_html(self.second_member))

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Rich Quote")
		self.assertIn("quoted you", rows[0].message)

	def test_quoting_yourself_creates_no_notification(self):
		discussion = create_discussion("Plain thread", self.space, owner=self.member)
		with self.as_user(self.member):
			create_comment(discussion, content=quote_html(self.member))

		self.assertEqual(self.notifications_for(self.member), [])

	def test_a_mention_of_a_deleted_user_does_not_block_the_post(self):
		"""A mention outlives the account it names, and GP Notification.to_user is a Link.

		Publishing a draft written before the mentioned user was deleted used to fail with
		LinkValidationError, taking the whole discussion insert with it.
		"""
		with self.as_user(self.member):
			discussion = create_discussion(
				"Ghost mention", self.space, content=mention_html("ghost@example.com", "Ghost")
			)

		self.assertTrue(frappe.db.exists("GP Discussion", discussion.name))
		self.assertEqual(self.notifications_for("ghost@example.com"), [])

	def test_a_rich_quote_of_a_deleted_author_does_not_block_the_post(self):
		discussion = create_discussion("Plain thread", self.space, owner=self.member)
		with self.as_user(self.member):
			comment = create_comment(discussion, content=quote_html("ghost@example.com"))

		self.assertTrue(frappe.db.exists("GP Comment", comment.name))
		self.assertEqual(self.notifications_for("ghost@example.com"), [])

	def test_a_mentioned_quoted_author_is_notified_only_once(self):
		discussion = create_discussion("Plain thread", self.space, owner=self.second_member)
		content = quote_html(self.second_member) + mention_html(self.second_member, "Second Member")
		with self.as_user(self.member):
			create_comment(discussion, content=content)

		rows = self.notifications_for(self.second_member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Mention")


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

	# Eight reads, regardless of audience size: the space's enabled Gameplan Admins and Members,
	# removal status, GP Project (name/team/visibility), the GP Project and GP Team membership
	# rows, GP Guest Access, GP Team.visibility, and Has Role.
	AUDIENCE_QUERY_BUDGET = 8

	def test_everyone_audience_query_count_does_not_grow_with_the_member_list(self):
		space = create_space("Joined", self.community, members=[self.member, self.second_member])
		discussion = create_discussion("Everyone thread", space, owner=self.member)
		doc = frappe.get_doc("GP Discussion", discussion.name)

		# Warm document metadata before measuring the audience queries.
		doc._everyone_audience()
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			small_audience = doc._everyone_audience()
		self.assertEqual(queries.call_count, self.AUDIENCE_QUERY_BUDGET)

		extra_members = [
			create_member(f"everyone_scale_{index}@example.com", f"Scale {index}") for index in range(20)
		]
		space = frappe.get_doc("GP Project", space.name)
		for user in extra_members:
			space.append("members", {"user": user.name})
		space.save(ignore_permissions=True)

		doc._everyone_audience()
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			large_audience = doc._everyone_audience()
		self.assertEqual(queries.call_count, self.AUDIENCE_QUERY_BUDGET)

		# The resolver really did answer for 20 more people at the same query cost —
		# otherwise a budget this size could be met by simply returning nothing.
		self.assertEqual(len(large_audience), len(small_audience) + len(extra_members))


class TestReplyNotifications(NotificationTestCase):
	def setUp(self):
		super().setUp()
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)

	def test_reply_mentioning_the_discussion_owner_notifies_them(self):
		with self.as_user(self.second_member):
			create_comment(self.discussion, content=mention_html(self.member, "Member"))

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].from_user, self.second_member.name)
		self.assertEqual(str(rows[0].discussion), str(self.discussion.name))

	def test_reply_quoting_the_discussion_owner_notifies_them(self):
		with self.as_user(self.second_member):
			create_comment(self.discussion, content=quote_html(self.member))

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Rich Quote")

	def test_plain_reply_reaches_the_owner_through_unread_records_not_the_bell(self):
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

	def test_owners_own_reply_notifies_nobody(self):
		with self.as_user(self.member):
			create_comment(self.discussion, content="<p>Following up on my own post</p>")

		self.assertEqual(self.notifications_for(self.member), [])
		self.assertEqual(self.notifications_for(self.second_member), [])


class TestReactionNotifications(NotificationTestCase):
	def setUp(self):
		super().setUp()
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)

	def _react(self, doc, user, emoji="👍"):
		with self.as_user(user):
			frappe.get_doc(doc.doctype, doc.name).react(operations=[{"emoji": emoji, "operation": "add"}])

	def test_reaction_notifies_the_post_owner(self):
		self._react(self.discussion, self.second_member)

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Reaction")
		self.assertEqual(rows[0].message, f"{get_fullname(self.second_member.name)} reacted to your post")
		self.assertEqual(str(rows[0].discussion), str(self.discussion.name))

	def test_reacting_to_your_own_post_creates_no_notification(self):
		self._react(self.discussion, self.member)

		self.assertEqual(self.notifications_for(self.member), [])

	def test_your_own_reaction_is_not_counted_in_the_message(self):
		self._react(self.discussion, self.second_member)
		self._react(self.discussion, self.member, emoji="💖")

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].message, f"{get_fullname(self.second_member.name)} reacted to your post")

	def test_reaction_on_a_poll_notifies_its_author(self):
		poll = create_poll("Ship on Friday?", self.discussion, owner=self.member)

		self._react(poll, self.second_member)

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].type, "Reaction")
		self.assertEqual(rows[0].message, f"{get_fullname(self.second_member.name)} reacted to your poll")
		self.assertEqual(str(rows[0].poll), str(poll.name))
		self.assertEqual(str(rows[0].discussion), str(self.discussion.name))

	def test_reacting_to_your_own_poll_creates_no_notification(self):
		poll = create_poll("Ship on Friday?", self.discussion, owner=self.member)

		self._react(poll, self.member)

		self.assertEqual(self.notifications_for(self.member), [])

	def test_poll_reaction_does_not_notify_an_author_who_cannot_see_the_space(self):
		private_space = create_space(
			"Secret Plans",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		discussion = create_discussion("Secret thread", private_space, owner=self.member)
		poll = create_poll("Secret poll", discussion, owner=self.outsider)

		self._react(poll, self.second_member)

		self.assertEqual(self.notifications_for(self.outsider), [])

	def test_poll_and_discussion_reactions_create_distinct_notifications(self):
		poll = create_poll("Ship on Friday?", self.discussion, owner=self.member)
		self._react(poll, self.second_member)
		self._react(poll, self.admin, emoji="💖")

		self._react(self.discussion, self.second_member)

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 2)
		poll_row = next(row for row in rows if row.poll)
		discussion_row = next(row for row in rows if not row.poll)
		self.assertEqual(str(poll_row.poll), str(poll.name))
		self.assertEqual(str(poll_row.discussion), str(self.discussion.name))
		self.assertEqual(
			poll_row.message,
			f"{get_fullname(self.admin.name)} and {get_fullname(self.second_member.name)} reacted to your poll",
		)
		self.assertEqual(frappe.parse_json(poll_row.reacted_by), [self.admin.name, self.second_member.name])
		self.assertEqual(str(discussion_row.discussion), str(self.discussion.name))
		self.assertEqual(
			discussion_row.message, f"{get_fullname(self.second_member.name)} reacted to your post"
		)

	def test_comment_and_discussion_reactions_create_distinct_notifications(self):
		comment = create_comment(self.discussion, owner=self.member)
		self._react(comment, self.second_member)

		self._react(self.discussion, self.second_member)

		rows = self.notifications_for(self.member)
		self.assertEqual(len(rows), 2)
		comment_row = next(row for row in rows if row.comment)
		discussion_row = next(row for row in rows if not row.comment)
		self.assertEqual(str(comment_row.comment), str(comment.name))
		self.assertEqual(str(comment_row.discussion), str(self.discussion.name))
		self.assertEqual(
			comment_row.message, f"{get_fullname(self.second_member.name)} reacted to your reply"
		)
		self.assertEqual(str(discussion_row.discussion), str(self.discussion.name))
		self.assertEqual(
			discussion_row.message, f"{get_fullname(self.second_member.name)} reacted to your post"
		)

	def test_modified_is_the_newest_reaction_and_marking_read_keeps_it(self):
		"""The bell sorts and dates rows by `modified`, so it must track news, not reads."""
		self._react(self.discussion, self.second_member)
		name = self.notifications_for(self.member)[0].name
		backdated = "2026-01-01 10:00:00"
		frappe.db.set_value("GP Notification", name, "modified", backdated, update_modified=False)

		with self.as_user(self.member):
			notification = frappe.get_doc("GP Notification", name)
			notification.read = 1
			notification.save()
		self.assertEqual(str(frappe.db.get_value("GP Notification", name, "modified")), backdated)

		self._react(self.discussion, self.second_member, emoji="🎉")
		row = frappe.db.get_value("GP Notification", name, ["modified", "read"], as_dict=True)
		self.assertGreater(str(row.modified), backdated)
		self.assertEqual(row.read, 0)


class TestUnreadNotificationsCount(NotificationTestCase):
	def test_anonymous_caller_is_denied(self):
		with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
			frappe.is_whitelisted(unread_notifications)

	def test_counts_only_the_session_users_unread_rows(self):
		before = {
			user.name: self.unread_count(user) for user in (self.member, self.second_member, self.outsider)
		}
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, read=1)
		_make_notification(self.second_member.name, read=0)

		# Two of member's four rows are unread and one belongs to member2; the count is
		# per session user and ignores rows already marked read.
		self.assertEqual(self.unread_count(self.member), before[self.member.name] + 2)
		self.assertEqual(self.unread_count(self.second_member), before[self.second_member.name] + 1)
		self.assertEqual(self.unread_count(self.outsider), before[self.outsider.name])

	def test_removed_discussion_counts_match_the_unread_list_and_recover_on_restore(self):
		before = self.unread_count(self.member)
		visible = create_discussion("Visible notification", self.space)
		removed = create_discussion("Removed notification", self.space)
		_make_notification(self.member.name, discussion=visible.name, read=0)
		removed_notification = _make_notification(self.member.name, discussion=removed.name, read=0)
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, discussion=visible.name, read=1)
		_make_notification(self.second_member.name, discussion=removed.name, read=0)
		self.assertEqual(self.unread_count(self.member), before + 3)

		for action in ("hide", "delete_spam"):
			with self.subTest(action=action):
				getattr(removed, action)("Notification visibility test")
				with self.as_user(self.member):
					listed = frappe.get_list("GP Notification", filters={"read": 0}, pluck="name")
					self.assertNotIn(removed_notification.name, listed)
					self.assertEqual(unread_notifications(), len(listed))
				self.assertEqual(unread_notification_count(self.member.name), before + 2)
				removed.restore()
				self.assertEqual(self.unread_count(self.member), before + 3)
				self.assertEqual(frappe.db.get_value("GP Notification", removed_notification.name, "read"), 0)

	def test_a_new_mention_increments_the_count(self):
		before = self.unread_count(self.second_member)

		space = create_space("Product", self.community)
		with self.as_user(self.member):
			create_discussion(
				"Mention thread", space, content=mention_html(self.second_member, "Second Member")
			)

		self.assertEqual(self.unread_count(self.second_member), before + 1)


class TestMarkNotificationsAsRead(NotificationTestCase):
	def test_mark_all_notifications_as_read_clears_the_count(self):
		_make_notification(self.member.name, read=0)
		_make_notification(self.member.name, read=0)

		with self.as_user(self.member):
			mark_all_notifications_as_read()

		# Nothing of member's is left unread, whatever the table held before.
		self.assertEqual(self.unread_count(self.member), 0)

	def test_mark_all_notifications_as_read_leaves_other_users_alone(self):
		mine = _make_notification(self.member.name, read=0)
		theirs = _make_notification(self.second_member.name, read=0)

		with self.as_user(self.member):
			mark_all_notifications_as_read()

		self.assertEqual(frappe.db.get_value("GP Notification", mine.name, "read"), 1)
		self.assertEqual(frappe.db.get_value("GP Notification", theirs.name, "read"), 0)

	def test_clear_notifications_marks_matching_rows_read(self):
		discussion = create_discussion("Clear D1", self.space, content="x")
		matching = _make_notification(self.member.name, discussion=discussion.name, read=0)
		unrelated = _make_notification(self.member.name, read=0)

		GPNotification.clear_notifications(discussion=discussion.name, user=self.member.name)

		# Only the discussion-scoped row is cleared; the unrelated one stays unread.
		self.assertEqual(frappe.db.get_value("GP Notification", matching.name, "read"), 1)
		self.assertEqual(frappe.db.get_value("GP Notification", unrelated.name, "read"), 0)

	def test_clear_notifications_handles_empty_link_values_for_autoincrement_names(self):
		user = create_member("test_notification_empty_link@example.com")
		discussion = create_discussion("Notification Empty Link Discussion", self.space)
		comment = create_comment(discussion, content="Unrelated notification")
		matching = _make_notification(user.name, discussion=discussion.name, read=0)
		unrelated = _make_notification(user.name, discussion="", comment=comment.name, read=0)

		GPNotification.clear_notifications(discussion=discussion.name, user=user.name)

		self.assertEqual(frappe.db.get_value("GP Notification", matching.name, "read"), 1)
		self.assertEqual(frappe.db.get_value("GP Notification", unrelated.name, "read"), 0)

	def test_clear_notifications_marks_only_the_matching_poll_notification_read(self):
		discussion = create_discussion("Poll notification thread", self.space)
		poll = create_poll("Clear this poll", discussion)
		matching = _make_notification(self.member.name, poll=poll.name, read=0)
		unrelated = _make_notification(self.member.name, discussion=discussion.name, read=0)

		GPNotification.clear_notifications(poll=poll.name, user=self.member.name)

		self.assertEqual(frappe.db.get_value("GP Notification", matching.name, "read"), 1)
		self.assertEqual(frappe.db.get_value("GP Notification", unrelated.name, "read"), 0)

	def test_deleting_a_poll_clears_its_notification_link(self):
		discussion = create_discussion("Delete poll notification thread", self.space)
		poll = create_poll("Delete this poll", discussion, owner=self.member)
		notification = _make_notification(self.member.name, poll=poll.name, read=0)

		with self.as_user(self.member):
			frappe.delete_doc("GP Poll", poll.name)

		self.assertIsNone(frappe.db.get_value("GP Notification", notification.name, "poll"))
