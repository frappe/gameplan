# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""The reaction toggle itself (gameplan/mixins/reactions.py::HasReactions.react).

Who may react is the guest-participation spec's job
(`features/test_guest_participation.py`) and what a reaction notifies — including the
unread flag, which changes notify, and one row per post — is the notifications spec's
(`features/test_notifications.py`). What is left — and what this file owns — is the
operation contract of `react`:

- a reaction is identified by (user, emoji), so add is idempotent and remove is scoped
  to the acting user's own row,
- a batch of operations is applied in order (that is how the debounced frontend sends
  a quick toggle),
- garbage in a batch is ignored, not stored,
- reacting never touches the post itself.
"""

import threading

import frappe
from frappe.tests import IntegrationTestCase

from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_poll,
	create_space,
	create_task,
)
from gameplan.tests.search_isolation import guard_real_index
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS

THUMBS_UP = "\U0001f44d"
HEART = "\U0001f496"


def add(emoji):
	return {"emoji": emoji, "operation": "add"}


def remove(emoji):
	return {"emoji": emoji, "operation": "remove"}


class ReactionTestCase(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)
		self.comment = create_comment(self.discussion, owner=self.member)
		self.poll = create_poll("Lunch?", self.discussion, owner=self.member)

	def react(self, doc, user, operations):
		with self.as_user(user):
			return frappe.get_doc(doc.doctype, doc.name).react(operations=operations)

	def stored_reactions(self, doc):
		"""(user, emoji) pairs as they are stored, read back from the database."""
		return [
			(row.user, row.emoji)
			for row in frappe.get_all(
				"GP Reaction",
				filters={"reference_doctype": doc.doctype, "reference_name": doc.name},
				fields=["user", "emoji"],
				order_by="name asc",
			)
		]


class TestReact(ReactionTestCase):
	def test_a_reaction_is_identified_by_user_and_emoji(self):
		reactions = self.react(self.discussion, self.second_member, [add(THUMBS_UP)])
		# react returns the updated reactions.
		self.assertEqual([(r.user, r.emoji) for r in reactions], [(self.second_member.name, THUMBS_UP)])

		# Adding the same emoji twice stores one row.
		self.react(self.discussion, self.second_member, [add(THUMBS_UP)])
		self.assertEqual(self.stored_reactions(self.discussion), [(self.second_member.name, THUMBS_UP)])

		# A user can hold several different emojis, and two users the same one.
		self.react(self.discussion, self.second_member, [add(HEART)])
		self.react(self.discussion, self.member, [add(THUMBS_UP)])
		self.assertEqual(
			self.stored_reactions(self.discussion),
			[
				(self.second_member.name, THUMBS_UP),
				(self.second_member.name, HEART),
				(self.member.name, THUMBS_UP),
			],
		)

		# Remove takes back only the acting user's own row, and only the named emoji.
		self.react(self.discussion, self.second_member, [remove(THUMBS_UP)])
		self.assertEqual(
			self.stored_reactions(self.discussion),
			[(self.second_member.name, HEART), (self.member.name, THUMBS_UP)],
		)

		# Removing a reaction that was never added changes nothing.
		self.react(self.discussion, self.admin, [remove(THUMBS_UP)])
		self.react(self.discussion, self.second_member, [remove(THUMBS_UP)])
		self.assertEqual(
			self.stored_reactions(self.discussion),
			[(self.second_member.name, HEART), (self.member.name, THUMBS_UP)],
		)

	def test_a_batch_is_applied_in_order(self):
		"""The frontend debounces a quick tap-tap into one batch, so the last operation
		on an emoji is the state the user ends up with."""
		self.react(self.discussion, self.second_member, [add(THUMBS_UP), add(HEART), remove(THUMBS_UP)])

		self.assertEqual(self.stored_reactions(self.discussion), [(self.second_member.name, HEART)])

	def test_comments_and_polls_react_like_discussions(self):
		"""Poll.vue renders the same Reactions component on a poll, so GP Poll has to
		answer `react` exactly like a discussion or a comment does."""
		with self.as_user(self.member):
			frappe.get_doc("GP Poll", self.poll.name).submit_vote("Yes")

		for post in (self.comment, self.poll):
			with self.subTest(post.doctype):
				self.react(post, self.second_member, [add(THUMBS_UP)])
				self.assertEqual(self.stored_reactions(post), [(self.second_member.name, THUMBS_UP)])
				self.react(post, self.second_member, [remove(THUMBS_UP)])
				self.assertEqual(self.stored_reactions(post), [])

		# Reacting leaves the poll and its votes untouched.
		poll = frappe.get_doc("GP Poll", self.poll.name)
		self.assertEqual(poll.title, "Lunch?")
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "Yes")])
		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([o.title for o in poll.options], ["Yes", "No"])

	def test_reacting_leaves_the_post_untouched(self):
		original = frappe.get_doc("GP Discussion", self.discussion.name)
		self.assertFalse(frappe.db.get_value("GP Comment", self.comment.name, "edited_at"))

		self.react(self.discussion, self.second_member, [add(THUMBS_UP)])
		self.react(self.comment, self.second_member, [add(THUMBS_UP)])

		updated = frappe.get_doc("GP Discussion", self.discussion.name)
		self.assertEqual(updated.title, original.title)
		self.assertEqual(updated.content, original.content)
		self.assertEqual(updated.owner, original.owner)
		# Someone editing the post must not hit a timestamp conflict because of a reaction.
		self.assertEqual(updated.modified, original.modified)
		self.assertFalse(frappe.db.get_value("GP Comment", self.comment.name, "edited_at"))

	def test_reactions_survive_stale_copies_and_edits(self):
		"""Each request loads the post before it reacts. A reaction that lands in between
		must neither fail the later one nor be lost by it — nor by someone editing a copy
		of the post they loaded earlier."""
		with self.as_user(self.second_member):
			loaded_before = frappe.get_doc("GP Discussion", self.discussion.name)
		with self.as_user(self.member):
			editor_copy = frappe.get_doc("GP Discussion", self.discussion.name)

		self.react(self.discussion, self.admin, [add(HEART)])
		with self.as_user(self.second_member):
			loaded_before.react(operations=[add(THUMBS_UP)])
		expected = [(self.admin.name, HEART), (self.second_member.name, THUMBS_UP)]
		self.assertEqual(self.stored_reactions(self.discussion), expected)

		with self.as_user(self.member):
			editor_copy.title = "Welcome thread (edited)"
			editor_copy.save()
		self.assertEqual(self.stored_reactions(self.discussion), expected)

		with self.as_user(self.member):
			discussion = frappe.get_doc("GP Discussion", self.discussion.name)
			discussion.title = "Welcome thread (edited again)"
			discussion.save()
		self.assertEqual(self.stored_reactions(self.discussion), expected)

	def test_garbage_in_a_batch_is_ignored(self):
		self.react(self.discussion, self.member, [add(THUMBS_UP)])

		# An empty batch returns the current reactions and changes nothing.
		reactions = self.react(self.discussion, self.second_member, [])
		self.assertEqual([(r.user, r.emoji) for r in reactions], [(self.member.name, THUMBS_UP)])

		with self.assertRaises(frappe.FrappeTypeError):
			self.react(self.discussion, self.second_member, {"emoji": THUMBS_UP, "operation": "add"})

		# An operation without an emoji, or with an unknown verb, is skipped.
		self.react(
			self.discussion,
			self.second_member,
			[{"operation": "add"}, {"emoji": HEART, "operation": "toggle"}],
		)
		self.assertEqual(self.stored_reactions(self.discussion), [(self.member.name, THUMBS_UP)])

		# Over HTTP the payload arrives as a JSON string, not a list.
		self.react(self.discussion, self.second_member, frappe.as_json([add(THUMBS_UP)]))
		self.assertEqual(
			self.stored_reactions(self.discussion),
			[(self.member.name, THUMBS_UP), (self.second_member.name, THUMBS_UP)],
		)

	def test_reactions_authorize_the_stored_post(self):
		"""The v2 document-method route builds the post from fields the caller sends. A
		caller who names a post they cannot see, but sends a project they can see, must
		still be refused: the check reads the stored post, not the one sent."""
		private_space = create_space(
			"Leadership", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		private_discussion = create_discussion("Plans", private_space, owner=self.member)
		task = create_task("Hire", private_space, owner=self.member)
		self.react(private_discussion, self.member, [add(THUMBS_UP)])

		def forged(doc):
			"""`doc` as a caller could send it: in a space the caller can see, owned by them."""
			return frappe.get_doc(
				{
					"doctype": doc.doctype,
					"name": doc.name,
					"project": self.space.name,
					"title": "Forged",
					"owner": self.second_member.name,
					"__islocal": 1,
				}
			)

		with self.as_user(self.second_member):
			for label, attempt in (
				("react", lambda: forged(private_discussion).react(operations=[add(HEART)])),
				("empty react", lambda: forged(private_discussion).react(operations=[])),
				("discussion thread", lambda: forged(private_discussion).thread_reactions()),
				("task thread", lambda: forged(task).thread_reactions()),
			):
				with self.subTest(label), self.assertRaises(frappe.PermissionError):
					attempt()

		self.assertEqual(self.stored_reactions(private_discussion), [(self.member.name, THUMBS_UP)])

	def test_reactions_go_with_their_post(self):
		"""Only System Manager may delete GP Reaction rows, so these delete as the post's
		owner, an ordinary member, to show someone else's reaction does not block it."""
		for post in (self.discussion, self.comment, self.poll):
			self.react(post, self.second_member, [add(THUMBS_UP)])
		other_comment = create_comment(self.discussion, owner=self.member)
		other_poll = create_poll("Dinner?", self.discussion, owner=self.member)
		for post in (other_comment, other_poll):
			self.react(post, self.second_member, [add(THUMBS_UP)])

		with self.as_user(self.member):
			frappe.delete_doc("GP Comment", other_comment.name)
			frappe.delete_doc("GP Poll", other_poll.name)
		self.assertEqual(self.stored_reactions(other_comment), [])
		self.assertEqual(self.stored_reactions(other_poll), [])
		self.assertEqual(self.stored_reactions(self.comment), [(self.second_member.name, THUMBS_UP)])

		# Deleting a discussion deletes the reactions in its whole thread.
		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", self.discussion.name)
		for post in (self.discussion, self.comment, self.poll):
			self.assertEqual(self.stored_reactions(post), [])

	def test_a_thread_loads_the_reactions_of_everything_in_it(self):
		"""A thread page loads the reactions of everything in it with one request."""

		def thread_reactions(doc):
			with self.as_user(self.member):
				return [
					(row.reference_doctype, str(row.reference_name), row.user, row.emoji)
					for row in frappe.get_doc(doc.doctype, doc.name).thread_reactions()
				]

		# Reactions from other threads stay out.
		other = create_discussion("Other thread", self.space, owner=self.member)
		self.react(other, self.second_member, [add(THUMBS_UP)])
		self.react(create_comment(other, owner=self.member), self.second_member, [add(THUMBS_UP)])
		self.assertEqual(thread_reactions(self.discussion), [])

		self.react(self.discussion, self.second_member, [add(THUMBS_UP)])
		self.react(self.comment, self.second_member, [add(HEART)])
		self.react(self.poll, self.member, [add(THUMBS_UP)])
		self.assertEqual(
			thread_reactions(self.discussion),
			[
				("GP Discussion", str(self.discussion.name), self.second_member.name, THUMBS_UP),
				("GP Comment", str(self.comment.name), self.second_member.name, HEART),
				("GP Poll", str(self.poll.name), self.member.name, THUMBS_UP),
			],
		)

		task = create_task("Ship it", self.space, owner=self.member)
		task_comment = frappe.get_doc(
			doctype="GP Comment", reference_doctype="GP Task", reference_name=task.name, content="Done"
		).insert(ignore_permissions=True)
		self.react(task_comment, self.second_member, [add(HEART)])
		self.assertEqual(
			thread_reactions(task),
			[("GP Comment", str(task_comment.name), self.second_member.name, HEART)],
		)


class TestReactionsAtTheSameMoment(IntegrationTestCase):
	"""Many people reacting to one post at the same moment, each from their own connection.

	Every other test here reacts one call after another in a single transaction, so none
	of them fails if the locks in `react` go away. Here each person reacts from their own
	database connection, and every connection reads the post before any of them reacts.
	So each one holds a snapshot that is out of date by the time it writes, as concurrent
	requests do.

	The other connections can only see committed data, so this test commits its fixtures
	and deletes them afterwards. SQLite has no row locks to test, so it runs on MariaDB only.
	"""

	PEOPLE = 6

	def setUp(self):
		if frappe.db.db_type != "mariadb":
			self.skipTest("Tests MariaDB row locks")
		frappe.set_user("Administrator")
		guard_real_index(self)
		self.users = []
		self.community = None
		self.addCleanup(self.delete_committed_fixtures)

		suffix = frappe.generate_hash(length=8)
		self.owner = create_member(f"reaction_owner_{suffix}@example.com", "Owner")
		self.people = [
			create_member(f"reactor_{i}_{suffix}@example.com", f"Reactor {i}") for i in range(self.PEOPLE)
		]
		self.users = [self.owner.name, *(person.name for person in self.people)]
		self.community = create_community(f"Reactions {suffix}", members=[self.owner, *self.people])
		space = create_space("Reactions", self.community)
		self.discussion = create_discussion("Popular post", space, owner=self.owner)
		frappe.db.commit()

	def delete_committed_fixtures(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		if self.users:
			frappe.db.delete("GP Notification", {"to_user": ["in", self.users]})
		if self.community and frappe.db.exists("GP Team", self.community.name):
			frappe.delete_doc("GP Team", self.community.name, ignore_permissions=True, force=True)
		for user in self.users:
			if frappe.db.exists("User", user):
				frappe.delete_doc("User", user, ignore_permissions=True, force=True)
		frappe.db.commit()

	def react_at_once(self, users):
		"""Each of `users` reacts 👍 from their own connection, after all of them have read
		the post. Returns the errors they hit."""
		errors = []
		everyone_has_read = threading.Barrier(len(users))
		site, sites_path = frappe.local.site, frappe.local.sites_path

		def react_from_own_connection(user):
			frappe.init(site, sites_path=sites_path)
			try:
				frappe.connect()
				frappe.set_user(user)
				post = frappe.get_doc("GP Discussion", self.discussion.name)
				everyone_has_read.wait(timeout=30)
				post.react(operations=[add(THUMBS_UP)])
				frappe.db.commit()
			except Exception as error:
				errors.append(f"{user}: {error!r}")
				frappe.db.rollback()
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=react_from_own_connection, args=(user,)) for user in users]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=60)
		self.assertFalse(any(thread.is_alive() for thread in threads), "a reaction never finished")
		# Read what the other connections committed, not this connection's snapshot.
		frappe.db.rollback()
		return errors

	def stored_reactions(self):
		return frappe.get_all(
			"GP Reaction",
			filters={"reference_doctype": "GP Discussion", "reference_name": str(self.discussion.name)},
			fields=["user", "emoji"],
		)

	def test_everyone_reacting_at_once_succeeds_and_the_owner_gets_one_notification(self):
		# The first reaction creates the owner's notification, so the others all update
		# one shared row. That is where people used to see TimestampMismatchError.
		first, *rest = self.people
		frappe.set_user(first.name)
		frappe.get_doc("GP Discussion", self.discussion.name).react(operations=[add(THUMBS_UP)])
		frappe.set_user("Administrator")
		frappe.db.commit()

		self.assertEqual(self.react_at_once([person.name for person in rest]), [])

		self.assertCountEqual(
			self.stored_reactions(), [{"user": person.name, "emoji": THUMBS_UP} for person in self.people]
		)
		notifications = frappe.get_all(
			"GP Notification",
			filters={"to_user": self.owner.name, "type": "Reaction"},
			pluck="message",
		)
		self.assertEqual(len(notifications), 1)
		self.assertRegex(notifications[0], rf"^Reactor \d and {self.PEOPLE - 1} others reacted to your post$")

	def test_one_person_adding_the_same_emoji_from_two_tabs_at_once_stores_one_row(self):
		person = self.people[0].name

		self.assertEqual(self.react_at_once([person, person]), [])

		self.assertEqual(self.stored_reactions(), [{"user": person, "emoji": THUMBS_UP}])
