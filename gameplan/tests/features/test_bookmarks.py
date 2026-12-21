# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Bookmarks: a private, per-user reading list of posts.

A bookmark (GP Bookmark) is a personal row — like a draft, not like community
content. Whoever created it is the only one who may see it, and the only one who
may remove it. A bookmark with a `comment` points at that comment; one without
points at the discussion's opening post. Everything a user does with bookmarks goes
through the `add_bookmark` / `remove_bookmark` doc-methods on GP Discussion and
GP Comment, so read permission on the post is what gates *what* can be bookmarked.
"""

import frappe
from frappe.utils import add_to_date, now_datetime

from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_comment, create_community, create_discussion, create_space
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


def bookmark_rows(user=None, discussion=None):
	"""All GP Bookmark rows in the database, ignoring permissions.

	Used to assert the stored state, so a test never confuses "the row is gone"
	with "the row is hidden from this user".
	"""
	filters = {}
	if user is not None:
		filters["user"] = user.name
	if discussion is not None:
		filters["discussion"] = discussion.name
	return frappe.get_all("GP Bookmark", filters=filters, fields=["name", "user", "discussion", "comment"])


class BookmarkTestCase(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Acme", members=[self.member, self.second_member])
		self.space = create_space("Engineering", self.community)
		self.discussion = create_discussion("Welcome thread", self.space, owner=self.member)
		self.other_discussion = create_discussion("Second thread", self.space, owner=self.second_member)

	def add_bookmark(self, discussion, user):
		with self.as_user(user):
			frappe.get_doc("GP Discussion", discussion.name).add_bookmark()

	def remove_bookmark(self, discussion, user):
		with self.as_user(user):
			frappe.get_doc("GP Discussion", discussion.name).remove_bookmark()

	def add_comment_bookmark(self, comment, user):
		with self.as_user(user):
			frappe.get_doc("GP Comment", comment.name).add_bookmark()

	def remove_comment_bookmark(self, comment, user):
		with self.as_user(user):
			frappe.get_doc("GP Comment", comment.name).remove_bookmark()

	def private_comment(self):
		"""A comment in a space only `second_member` can see."""
		private_space = create_space(
			"Secret", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.second_member]
		)
		private_discussion = create_discussion("Secret thread", private_space, owner=self.second_member)
		return create_comment(private_discussion, content="<p>Hi</p>", owner=self.second_member)

	def is_opening_post_bookmarked(self, user):
		with self.as_user(user):
			return frappe.get_doc("GP Discussion", self.discussion.name).as_dict().is_bookmarked


class TestBookmarks(BookmarkTestCase):
	def test_bookmarking_a_discussion(self):
		# Removing a bookmark that does not exist does nothing.
		self.remove_bookmark(self.discussion, self.member)
		self.assertEqual(bookmark_rows(), [])

		self.add_bookmark(self.discussion, self.member)
		self.add_bookmark(self.discussion, self.member)
		[row] = bookmark_rows()
		self.assertEqual(row.user, self.member.name)
		self.assertEqual(str(row.discussion), str(self.discussion.name))
		self.assertEqual(bookmark_rows(discussion=self.other_discussion), [])

		# `is_bookmarked` is per user.
		self.assertTrue(self.is_opening_post_bookmarked(self.member))
		self.assertFalse(self.is_opening_post_bookmarked(self.second_member))

		# A saved doc comes back from the client carrying the keys `as_dict` added.
		# `is_bookmarked` is not a docfield, so `Document.update` sets it as a plain
		# attribute. If a method shared that name it would be shadowed by the bool and the
		# re-serialisation frappe does after every save would blow up.
		with self.as_user(self.member):
			posted_back = frappe.get_doc(frappe.get_doc("GP Discussion", self.discussion.name).as_dict())
			self.assertTrue(posted_back.as_dict().is_bookmarked)

		# Removing a bookmark leaves the other user's bookmark alone.
		self.add_bookmark(self.discussion, self.second_member)
		self.remove_bookmark(self.discussion, self.member)
		self.assertEqual(bookmark_rows(user=self.member), [])
		self.assertEqual(len(bookmark_rows(user=self.second_member)), 1)

	def test_bookmarking_a_comment(self):
		comment = create_comment(self.discussion, content="<p>Ship it on Friday</p>", owner=self.member)

		self.add_comment_bookmark(comment, self.second_member)
		self.add_comment_bookmark(comment, self.second_member)
		[row] = bookmark_rows()
		self.assertEqual(row.user, self.second_member.name)
		self.assertEqual(str(row.discussion), str(self.discussion.name))
		self.assertEqual(str(row.comment), str(comment.name))
		# Bookmarking a comment does not bookmark the opening post.
		self.assertFalse(self.is_opening_post_bookmarked(self.second_member))

		self.remove_comment_bookmark(comment, self.second_member)
		self.assertEqual(bookmark_rows(), [])

		# Opening-post and comment bookmarks are removed separately.
		self.add_bookmark(self.discussion, self.member)
		self.add_comment_bookmark(comment, self.member)
		self.remove_bookmark(self.discussion, self.member)
		[row] = bookmark_rows(user=self.member)
		self.assertEqual(str(row.comment), str(comment.name))

		self.add_bookmark(self.discussion, self.member)
		self.remove_comment_bookmark(comment, self.member)
		[row] = bookmark_rows(user=self.member)
		self.assertFalse(row.comment)

		# A bookmark without a comment is an opening-post bookmark.
		frappe.db.delete("GP Bookmark", {"name": row.name})
		frappe.get_doc(doctype="GP Bookmark", user=self.member.name, discussion=self.discussion.name).insert(
			ignore_permissions=True
		)
		self.assertTrue(self.is_opening_post_bookmarked(self.member))

	def test_deleting_a_post_removes_every_users_bookmarks_of_it(self):
		"""A bookmark points at a discussion with a Link field, so a leftover row both
		blocks the delete (link check) and dangles for the user who bookmarked it."""
		comment = create_comment(self.discussion, content="<p>Ship it on Friday</p>", owner=self.member)
		self.add_bookmark(self.discussion, self.second_member)
		self.add_comment_bookmark(comment, self.member)
		self.add_comment_bookmark(comment, self.second_member)

		with self.as_user(self.member):
			frappe.delete_doc("GP Comment", comment.name)
		[row] = bookmark_rows()
		self.assertFalse(row.comment)

		other_comment = create_comment(self.discussion, owner=self.member)
		self.add_bookmark(self.discussion, self.member)
		self.add_comment_bookmark(other_comment, self.second_member)
		with self.as_user(self.admin):
			frappe.delete_doc("GP Discussion", self.discussion.name)
		self.assertEqual(bookmark_rows(), [])

	def test_bookmarks_are_private_to_their_user(self):
		"""Bookmarks are private to the user who made them (see GPDraft for the same rule).

		Nothing in Gameplan enumerates another user's bookmarks, so scoping is by the
		`user` field for everyone — there is no admin view of a user's reading list.
		"""
		self.add_bookmark(self.discussion, self.member)
		self.add_bookmark(self.other_discussion, self.second_member)
		self.add_bookmark(self.discussion, self.admin)
		[mine] = [row.name for row in bookmark_rows(user=self.member)]
		[theirs] = [row.name for row in bookmark_rows(user=self.second_member)]
		[admins] = [row.name for row in bookmark_rows(user=self.admin)]

		for user, own in ((self.member, mine), (self.admin, admins), (self.guest, None)):
			with self.subTest(user=user.name), self.as_user(user):
				names = [row.name for row in frappe.get_list("GP Bookmark", fields=["name"])]
				self.assertEqual(names, [own] if own else [])

		self.assertTrue(frappe.has_permission("GP Bookmark", "read", doc=mine, user=self.member.name))
		self.assertFalse(frappe.has_permission("GP Bookmark", "read", doc=theirs, user=self.member.name))
		self.assertFalse(frappe.has_permission("GP Bookmark", "read", doc=mine, user=self.admin.name))

		with self.as_user(self.member):
			with self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("GP Bookmark", theirs)
			forged = frappe.get_doc(
				doctype="GP Bookmark", user=self.second_member.name, discussion=self.discussion.name
			)
			with self.assertRaises(frappe.PermissionError):
				forged.insert()
		self.assertEqual([row.name for row in bookmark_rows(user=self.second_member)], [theirs])

		# A comment bookmark must point at a comment inside the bookmarked discussion, so
		# it cannot smuggle in a comment from a space the user cannot see.
		private_comment = self.private_comment()
		with self.as_user(self.member):
			bookmark = frappe.get_doc(
				doctype="GP Bookmark",
				user=self.member.name,
				discussion=self.discussion.name,
				comment=private_comment.name,
			)
			with self.assertRaises(frappe.ValidationError):
				bookmark.insert()
		self.assertEqual([row.name for row in bookmark_rows(user=self.member)], [mine])


class TestBookmarksFeed(BookmarkTestCase):
	"""The Bookmarks page is `get_discussions(filters={"feed_type": "bookmarks"})`."""

	def bookmarks_feed_rows(self, user):
		with self.as_user(user):
			return get_discussions(filters={"feed_type": "bookmarks"}, limit=20)

	def bookmarks_feed(self, user):
		return [str(d.name) for d in self.bookmarks_feed_rows(user)]

	def test_the_feed_lists_only_the_users_own_bookmarks(self):
		self.assertEqual(self.bookmarks_feed(self.member), [])

		self.add_bookmark(self.other_discussion, self.second_member)
		self.assertEqual(self.bookmarks_feed(self.member), [])

		self.add_bookmark(self.discussion, self.member)
		self.assertEqual(self.bookmarks_feed(self.member), [str(self.discussion.name)])

		self.remove_bookmark(self.discussion, self.member)
		self.assertEqual(self.bookmarks_feed(self.member), [])

		# A bookmarked discussion in a space the user lost access to drops out.
		private_space = create_space(
			"Secret Plans", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		private_discussion = create_discussion("Secret thread", private_space, owner=self.member)
		self.add_bookmark(private_discussion, self.member)
		self.assertEqual(self.bookmarks_feed(self.member), [str(private_discussion.name)])

		space = frappe.get_doc("GP Project", private_space.name)
		space.members = []
		space.save(ignore_permissions=True)
		self.assertEqual(self.bookmarks_feed(self.member), [])

	def test_the_feed_previews_each_bookmarked_post_newest_first(self):
		comment = create_comment(self.discussion, content="<p>Ship it</p>", owner=self.second_member)
		create_comment(self.discussion, content="<p>A later reply</p>", owner=self.member)
		self.add_bookmark(self.discussion, self.member)
		self.add_comment_bookmark(comment, self.member)
		opening_post_bookmark = frappe.db.get_value(
			"GP Bookmark", {"user": self.member.name, "comment": ("is", "not set")}, "name"
		)
		frappe.db.set_value(
			"GP Bookmark",
			opening_post_bookmark,
			"creation",
			add_to_date(now_datetime(), hours=1),
			update_modified=False,
		)

		opening_post, bookmarked_comment = self.bookmarks_feed_rows(self.member)

		self.assertEqual({str(opening_post.name), str(bookmarked_comment.name)}, {str(self.discussion.name)})
		self.assertFalse(opening_post.bookmarked_comment)
		self.assertEqual(opening_post.bookmarked_post_by, self.member.name)
		self.assertEqual(opening_post.bookmarked_post_content, "Test content")

		self.assertEqual(str(bookmarked_comment.bookmarked_comment), str(comment.name))
		self.assertEqual(bookmarked_comment.bookmarked_post_by, self.second_member.name)
		self.assertEqual(bookmarked_comment.bookmarked_post_content, "Ship it")
		self.assertEqual(str(bookmarked_comment.bookmarked_post_at), str(comment.creation))

	def test_the_feed_skips_comments_it_must_not_show(self):
		# A comment from another discussion, written straight to the table past the
		# insert-time check.
		frappe.get_doc(
			doctype="GP Bookmark",
			user=self.member.name,
			discussion=self.discussion.name,
			comment=self.private_comment().name,
		).db_insert()
		self.assertEqual(self.bookmarks_feed_rows(self.member), [])

		# A comment that was soft-deleted.
		comment = create_comment(self.other_discussion, content="<p>Ship it</p>", owner=self.second_member)
		self.add_comment_bookmark(comment, self.member)
		frappe.db.set_value("GP Comment", comment.name, "deleted_at", now_datetime(), update_modified=False)
		self.assertEqual(self.bookmarks_feed_rows(self.member), [])
