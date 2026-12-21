# Copyright (c) 2025, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Draft behaviour: the one-draft-per-target rule and self-healing on read."""

from unittest.mock import patch

import frappe
from frappe.api.v2 import create_doc, update_doc
from frappe.utils import add_to_date, get_datetime, now_datetime

from gameplan.gameplan.doctype.gp_draft.gp_draft import (
	GPDraft,
	commit_draft,
	find_my_draft,
	get_my_drafts,
	publish_draft,
	publish_due_drafts,
	schedule_draft,
	unschedule_draft,
)
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_space,
	create_task,
	grant_guest_access,
	set_owner,
)
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
)


class TestDrafts(GameplanTestCase):
	"""On GameplanTestCase for its per-test rollback: these tests insert drafts and
	switch users, and without one the rows stay visible to the next test method."""

	def test_draft_is_writable_only_by_its_owner(self):
		"""A draft is readable by any member (a shared draft URL resolves), but writes are
		owner-scoped (if_owner): one member must not edit another's draft through the generic
		client API even with its name."""
		alice = create_member("draft_alice@example.com", "Alice")
		bob = create_member("draft_bob@example.com", "Bob")

		frappe.set_user(alice.name)
		draft = frappe.get_doc(
			doctype="GP Draft", type="Discussion", mode="New", content="Alice's private draft"
		).insert()

		# The owner can read and write their own draft.
		self.assertTrue(draft.has_permission("read"))
		self.assertTrue(draft.has_permission("write"))

		# Another member can read it (e.g. a shared URL) but cannot write to it.
		frappe.set_user(bob.name)
		self.assertTrue(frappe.has_permission("GP Draft", "read", doc=draft.name, user=bob.name))
		self.assertFalse(frappe.has_permission("GP Draft", "write", doc=draft.name, user=bob.name))
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("GP Draft", draft.name, "content", "Bob's edit")

	def test_drafts_are_not_enumerable_across_users(self):
		"""Share-by-link only: a member can read another's draft by name (the share URL), but a
		list/report query must not enumerate it — permission_query_conditions scopes lists to the
		owner. Guards the v1 frappe.client.get_list path, which bypasses the controller get_list."""
		alice = create_member("draft_alice@example.com", "Alice")
		bob = create_member("draft_bob@example.com", "Bob")

		frappe.set_user(alice.name)
		draft = frappe.get_doc(
			doctype="GP Draft", type="Discussion", mode="New", content="Alice's private draft"
		).insert()

		frappe.set_user(bob.name)
		# Enumeration (the leak path) must not surface Alice's draft for Bob.
		names = frappe.get_list("GP Draft", pluck="name")
		self.assertNotIn(draft.name, names)

		# Share-by-link still works: a direct read by name resolves.
		self.assertTrue(frappe.has_permission("GP Draft", "read", doc=draft.name, user=bob.name))

	def test_duplicate_singleton_drafts_self_heal_on_read(self):
		"""Singleton draft creation is a find-then-insert, so a rare race can leave two rows for
		one reply. Reads collapse them: find_my_draft keeps the newest and deletes the rest, so the
		composer resumes a single draft and the duplicate can't linger."""
		# reference_name is a Dynamic Link, validated on insert — point at a real discussion.
		team = create_community("Draft Heal Team")
		project = create_space("Draft Heal Space", team.name)
		discussion = create_discussion("Draft Heal Target", project.name)

		alice = create_member("draft_alice@example.com", "Alice")
		frappe.set_user(alice.name)

		# Simulate the race: two rows for the same (owner, type, mode, reference). reference_name is
		# a Dynamic Link stored as a string, and find_my_draft (whitelisted) type-checks it as str —
		# mirror the client, which always sends the name as a string.
		ref = dict(
			type="Comment",
			mode="New",
			reference_doctype="GP Discussion",
			reference_name=str(discussion.name),
		)
		older = frappe.get_doc(doctype="GP Draft", name="a" * 20, content="older", **ref).insert()
		newer = frappe.get_doc(doctype="GP Draft", content="newer", **ref).insert()

		result = find_my_draft(**ref)

		# The newest survives; the stale duplicate is gone.
		self.assertEqual(result["name"], newer.name)
		remaining = frappe.get_all("GP Draft", filters={"owner": alice.name, **ref}, pluck="name")
		self.assertEqual(remaining, [newer.name])
		self.assertFalse(frappe.db.exists("GP Draft", older.name))
		# Only the name is remembered; the discarded text is not kept anywhere.
		self.assertTrue(frappe.db.exists("GP Deleted Draft", older.name))
		self.assertFalse(
			frappe.db.exists("Deleted Document", {"deleted_doctype": "GP Draft", "deleted_name": older.name})
		)
		# The first device lost its save response, so recovery retries creating the old name.
		with self.assertRaises(frappe.DoesNotExistError):
			frappe.get_doc(doctype="GP Draft", name=older.name, content="retried", **ref).insert()
		self.assertEqual(
			frappe.get_all("GP Draft", filters={"owner": alice.name, **ref}, pluck="name"), [newer.name]
		)

	def test_deleting_a_comment_removes_its_edit_draft(self):
		alice = create_member("draft_comment_owner@example.com", "Draft Comment Owner")
		community = create_community("Draft Comment Community", members=[alice])
		space = create_space("Draft Comment Space", community)
		discussion = create_discussion("Draft Comment Discussion", space, owner=alice)
		comment = create_comment(discussion, content="Comment with an edit draft", owner=alice)

		frappe.set_user(alice.name)
		draft = frappe.get_doc(
			doctype="GP Draft",
			type="Comment",
			mode="Edit",
			reference_doctype="GP Comment",
			reference_name=str(comment.name),
			content="Uncommitted edit",
		).insert()

		frappe.delete_doc("GP Comment", comment.name)

		self.assertFalse(frappe.db.exists("GP Comment", comment.name))
		self.assertFalse(frappe.db.exists("GP Draft", draft.name))


def _insert_draft(**fields):
	"""Insert a draft as the current session user."""
	return frappe.get_doc(doctype="GP Draft", **fields).insert()


class TestDraftListScoping(GameplanTestCase):
	"""The v2 list hook is one of the two independent layers that keep drafts private."""

	def test_controller_list_query_scopes_drafts_to_the_session_user(self):
		"""`GPDraft.get_list` is the hook `/api/v2/document/GP Draft` hands its query to, and
		v2 keeps the *unnarrowed* query when the hook returns None. So the hook has to narrow
		on its own merits: this exercises it against a query built with permissions off, which
		is the only way to see the hook rather than the permission_query_conditions layer
		underneath it (gameplan.permissions.draft_query_conditions, which mirrors this rule)."""
		with self.as_user(self.member):
			mine = _insert_draft(type="Discussion", mode="New", content="my draft")
		with self.as_user(self.second_member):
			theirs = _insert_draft(type="Discussion", mode="New", content="their draft")

			query = frappe.qb.get_query(
				"GP Draft",
				fields=["name"],
				filters={"name": ["in", [mine.name, theirs.name]]},
				ignore_permissions=True,
			)
			narrowed = GPDraft.get_list(query)
			self.assertIsNotNone(narrowed, "get_list must return the narrowed query; v2 discards None")
			names = [row.name for row in narrowed.run(as_dict=True)]

		self.assertEqual(names, [theirs.name])


class TestDraftPublish(GameplanTestCase):
	"""Publishing turns a draft into a discussion and destroys the draft — a one-way step."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Draft Publish Community", members=[self.member])
		self.space = create_space("Draft Publish Space", self.community)

	def _draft(self, content="<p>draft body</p>"):
		with self.as_user(self.member):
			return _insert_draft(
				type="Discussion",
				mode="New",
				title="Draft title",
				content=content,
				project=self.space.name,
			)

	def test_publishing_creates_the_discussion_and_removes_the_draft(self):
		draft = self._draft()

		with self.as_user(self.member):
			discussion_name = publish_draft(draft.name)

		# The client routes to the new discussion using this name, so returning nothing
		# strands the author on a draft that no longer exists.
		self.assertIsNotNone(discussion_name)
		discussion = frappe.get_doc("GP Discussion", discussion_name)
		self.assertEqual(discussion.title, "Draft title")
		self.assertIn("draft body", discussion.content)
		self.assertEqual(str(discussion.project), str(self.space.name))
		self.assertFalse(frappe.db.exists("GP Draft", draft.name))

	def test_publishing_strips_image_query_params_from_the_content(self):
		"""Draft images carry a ?fid= pointer to the file attached to the draft. The draft is
		deleted on publish, so a surviving ?fid= renders as a broken image in the discussion."""
		draft = self._draft(content='<p><img src="/files/pic.png?fid=abc123"></p>')

		with self.as_user(self.member):
			discussion_name = publish_draft(draft.name)

		content = frappe.db.get_value("GP Discussion", discussion_name, "content")
		self.assertIn('src="/files/pic.png"', content)
		self.assertNotIn("fid=", content)

	def test_only_the_owner_can_publish_a_draft(self):
		"""Drafts are readable by name (share-by-link), so the publish gate is the only thing
		stopping another member turning someone's half-written draft into a public post."""
		draft = self._draft()

		with self.as_user(self.second_member):
			with self.assertRaises(frappe.ValidationError):
				publish_draft(draft.name)

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))
		self.assertEqual(frappe.db.count("GP Discussion", {"project": self.space.name}), 0)


class TestDraftCommit(GameplanTestCase):
	"""Committing finalises an edit whose content is already on the target document."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Draft Commit Community", members=[self.member])
		self.space = create_space("Draft Commit Space", self.community)
		self.discussion = create_discussion("Draft Commit Discussion", self.space, owner=self.member)

	def _target_and_draft(self, content):
		comment = create_comment(self.discussion, content=content, owner=self.member)
		with self.as_user(self.member):
			draft = _insert_draft(
				type="Comment",
				mode="Edit",
				reference_doctype="GP Comment",
				reference_name=str(comment.name),
				content=content,
			)
		return comment, draft

	def test_committing_leaves_already_clean_target_content_untouched(self):
		"""The target holds the finished text; commit only migrates attachments and deletes the
		draft. Rewriting the target here would silently blank an edit the user just saved."""
		comment, draft = self._target_and_draft("<p>the final wording</p>")
		saved = frappe.db.get_value("GP Comment", comment.name, "content")

		with self.as_user(self.member):
			commit_draft(draft.name, "GP Comment", str(comment.name))

		self.assertEqual(frappe.db.get_value("GP Comment", comment.name, "content"), saved)
		self.assertFalse(frappe.db.exists("GP Draft", draft.name))

	def test_committing_strips_image_query_params_from_the_target(self):
		"""Images pasted while editing point at the draft's copy of the file (?fid=). Commit
		reparents the file and must clear the pointer, or the edited comment shows a broken image."""
		comment, draft = self._target_and_draft('<p><img src="/files/pic.png?fid=abc123"></p>')

		with self.as_user(self.member):
			commit_draft(draft.name, "GP Comment", str(comment.name))

		content = frappe.db.get_value("GP Comment", comment.name, "content")
		self.assertIn('src="/files/pic.png"', content)
		self.assertNotIn("fid=", content)

	def test_a_reply_draft_commits_onto_a_task(self):
		task = create_task("Draft Commit Task", self.space, owner=self.member)
		image = '<p><img src="/files/pic.png?fid=abc123"></p>'
		frappe.db.set_value("GP Task", task.name, "description", image)

		with self.as_user(self.member):
			draft = _insert_draft(
				type="Comment",
				mode="New",
				reference_doctype="GP Task",
				reference_name=str(task.name),
				content="<p>a reply on the task</p>",
			)
			commit_draft(draft.name, "GP Task", str(task.name))

		self.assertFalse(frappe.db.exists("GP Draft", draft.name))
		self.assertNotIn("fid=", frappe.db.get_value("GP Task", task.name, "description"))

	def test_only_the_owner_can_commit_a_draft(self):
		comment, draft = self._target_and_draft("<p>the final wording</p>")

		with self.as_user(self.second_member):
			with self.assertRaises(frappe.ValidationError):
				commit_draft(draft.name, "GP Comment", str(comment.name))

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))

	def _reply_draft_with_attachment(self, user, discussion):
		with self.as_user(user):
			draft = _insert_draft(
				type="Comment",
				mode="New",
				reference_doctype="GP Discussion",
				reference_name=str(discussion.name),
				content="<p>a reply</p>",
			)
		attachment = frappe.get_doc(
			doctype="File",
			file_name="draft-commit-attachment.txt",
			is_private=1,
			content=b"attachment",
			attached_to_doctype="GP Draft",
			attached_to_name=draft.name,
		).insert(ignore_permissions=True)
		return draft, attachment

	def _attached_to(self, attachment):
		return frappe.db.get_value("File", attachment.name, ["attached_to_doctype", "attached_to_name"])

	def test_a_guest_reply_draft_moves_its_attachments_onto_the_discussion(self):
		grant_guest_access(self.guest, self.space)
		draft, attachment = self._reply_draft_with_attachment(self.guest, self.discussion)

		with self.as_user(self.guest):
			commit_draft(draft.name, "GP Discussion", str(self.discussion.name))

		self.assertEqual(self._attached_to(attachment), ("GP Discussion", str(self.discussion.name)))
		self.assertFalse(frappe.db.exists("GP Draft", draft.name))

	def test_a_draft_commits_only_onto_content_its_owner_can_write(self):
		private_space = create_space(
			"Draft Commit Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		private_discussion = create_discussion("Draft Commit Private", private_space, owner=self.member)
		draft, attachment = self._reply_draft_with_attachment(self.outsider, self.discussion)

		with self.as_user(self.outsider):
			with self.assertRaises(frappe.PermissionError):
				commit_draft(draft.name, "GP Discussion", str(private_discussion.name))
			with self.assertRaises(frappe.ValidationError):
				commit_draft(draft.name, "User", self.member.name)

		self.assertEqual(self._attached_to(attachment), ("GP Draft", draft.name))
		self.assertTrue(frappe.db.exists("GP Draft", draft.name))


class TestFinishingADraftWithItsWrite(GameplanTestCase):
	"""A write that names its draft (`draft` beside the fields it saves) deletes that draft in
	the same request. With two requests, a reload between them left the draft behind, and the
	composer reopened with text that was already posted."""

	NAME = "finishdraft000000001"

	def setUp(self):
		super().setUp()
		self.community = create_community("Draft Finish Community", members=[self.member])
		self.space = create_space("Draft Finish Space", self.community)
		self.discussion = create_discussion("Draft Finish Discussion", self.space, owner=self.member)

	def _reply_draft(self, user=None, name=NAME):
		with self.as_user(user or self.member):
			return _insert_draft(
				name=name,
				type="Comment",
				mode="New",
				reference_doctype="GP Discussion",
				reference_name=str(self.discussion.name),
				content="<p>my reply</p>",
			)

	def _post_reply(self, draft, content="<p>my reply</p>"):
		fields = frappe._dict(
			reference_doctype="GP Discussion",
			reference_name=str(self.discussion.name),
			content=content,
			draft=draft,
		)
		with self.as_user(self.member), patch.object(frappe.local, "form_dict", fields):
			return create_doc("GP Comment")

	def test_posting_a_reply_deletes_its_draft(self):
		draft = self._reply_draft()
		attachment = frappe.get_doc(
			doctype="File",
			file_name="draft-finish-attachment.txt",
			is_private=1,
			content=b"attachment",
			attached_to_doctype="GP Draft",
			attached_to_name=draft.name,
		).insert(ignore_permissions=True)

		comment = self._post_reply(draft.name, '<p><img src="/files/pic.png?fid=abc123"></p>')

		self.assertFalse(frappe.db.exists("GP Draft", draft.name))
		self.assertEqual(
			frappe.db.get_value("File", attachment.name, ["attached_to_doctype", "attached_to_name"]),
			("GP Comment", str(comment["name"])),
		)
		saved = frappe.db.get_value("GP Comment", comment["name"], ["content", "edited_at"], as_dict=True)
		self.assertNotIn("fid=", saved.content)
		self.assertIsNone(saved.edited_at)

	def test_a_draft_that_reaches_the_server_after_the_post_is_refused(self):
		"""An auto-save still on its way when the reply is posted must not create the draft again."""
		self._post_reply(self.NAME)

		with self.assertRaises(frappe.DoesNotExistError):
			self._reply_draft()

	def test_saving_an_edit_deletes_its_edit_draft(self):
		comment = create_comment(self.discussion, content="<p>before</p>", owner=self.member)
		with self.as_user(self.member):
			draft = _insert_draft(
				name=self.NAME,
				type="Comment",
				mode="Edit",
				reference_doctype="GP Comment",
				reference_name=str(comment.name),
				content="<p>after</p>",
			)
			fields = frappe._dict(content="<p>after</p>", draft=draft.name)
			with patch.object(frappe.local, "form_dict", fields):
				update_doc("GP Comment", str(comment.name))

		self.assertFalse(frappe.db.exists("GP Draft", draft.name))
		self.assertEqual(frappe.db.get_value("GP Comment", comment.name, "content"), "<p>after</p>")

	def _edit_post(self, draft):
		fields = frappe._dict(content="<p>the post, edited</p>", draft=draft)
		with self.as_user(self.member), patch.object(frappe.local, "form_dict", fields):
			update_doc("GP Discussion", str(self.discussion.name))

	def test_saving_a_post_edit_deletes_its_edit_draft(self):
		with self.as_user(self.member):
			draft = _insert_draft(
				name=self.NAME,
				type="Discussion",
				mode="Edit",
				reference_doctype="GP Discussion",
				reference_name=str(self.discussion.name),
				content="<p>the post, edited</p>",
			)

		self._edit_post(draft.name)

		self.assertFalse(frappe.db.exists("GP Draft", draft.name))

	def test_a_post_edit_cannot_finish_a_new_discussion_draft(self):
		"""A new-discussion draft has no reference, and neither has a discussion: nothing to
		match, so the write must not take it as its own."""
		with self.as_user(self.member):
			draft = _insert_draft(
				name=self.NAME, type="Discussion", mode="New", title="Unrelated", content="<p>later</p>"
			)

		with self.assertRaises(frappe.ValidationError):
			self._edit_post(draft.name)

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))

	def test_editing_a_reply_cannot_finish_a_new_reply_draft(self):
		"""A new-reply draft finishes only with a new comment, not with an edit of an older one
		on the same discussion."""
		comment = create_comment(self.discussion, content="<p>older reply</p>", owner=self.member)
		draft = self._reply_draft()

		fields = frappe._dict(content="<p>older reply, edited</p>", draft=draft.name)
		with (
			self.as_user(self.member),
			patch.object(frappe.local, "form_dict", fields),
			self.assertRaises(frappe.ValidationError),
		):
			update_doc("GP Comment", str(comment.name))

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))

	def test_a_draft_must_be_named_not_described(self):
		"""`draft` comes from the request body. A filter in its place must not reach the
		database, where it would tell the caller whether someone else's draft matches."""
		self._reply_draft(user=self.second_member)

		# One filter matches their draft and one matches nothing: both must fail the same way.
		for value in ({"owner": self.second_member.name}, {"owner": "nobody@example.com"}):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				self._post_reply(value)

	def test_a_write_cannot_finish_someone_elses_draft(self):
		draft = self._reply_draft(user=self.second_member)

		with self.assertRaises(frappe.ValidationError):
			self._post_reply(draft.name)

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))

	def test_a_write_cannot_finish_a_draft_for_something_else(self):
		other = create_discussion("Draft Finish Other", self.space, owner=self.member)
		with self.as_user(self.member):
			draft = _insert_draft(
				name=self.NAME,
				type="Comment",
				mode="New",
				reference_doctype="GP Discussion",
				reference_name=str(other.name),
				content="<p>a reply somewhere else</p>",
			)

		with self.assertRaises(frappe.ValidationError):
			self._post_reply(draft.name)

		self.assertTrue(frappe.db.exists("GP Draft", draft.name))


class TestFindMyDraft(GameplanTestCase):
	def test_find_my_draft_resolves_a_draft_that_has_no_reference(self):
		"""Not every singleton draft points at a target: an in-flight new post is keyed by
		(owner, type, mode) alone. That branch still has to hand the row back, or the composer
		reopens empty and the user's typing looks lost."""
		with self.as_user(self.member):
			draft = _insert_draft(type="Discussion", mode="New", content="resume this")

			result = find_my_draft(type="Discussion", mode="New")

		self.assertIsNotNone(result)
		self.assertEqual(result["name"], draft.name)
		self.assertIn("resume this", result["content"])


class TestMyDrafts(GameplanTestCase):
	"""The Drafts list: what it shows, what metadata it resolves, and what it must hide."""

	def setUp(self):
		super().setUp()
		self.community = create_community("My Drafts Community", members=[self.member])
		self.space = create_space("My Drafts Space", self.community)

	def test_lists_discussion_drafts_with_their_space(self):
		"""The row carries the space's title, community and privacy so the list can render and
		route without an N+1 round trip per draft."""
		with self.as_user(self.member):
			draft = _insert_draft(
				type="Discussion",
				mode="New",
				title="Half-written post",
				content="body",
				project=self.space.name,
			)

			drafts = get_my_drafts()

		self.assertEqual([row["name"] for row in drafts], [draft.name])
		row = drafts[0]
		self.assertEqual(row["kind"], "discussion")
		self.assertEqual(row["title"], "Half-written post")
		self.assertEqual(str(row["space"]), str(self.space.name))
		self.assertEqual(row["space_title"], "My Drafts Space")
		self.assertEqual(str(row["community"]), str(self.community.name))
		self.assertEqual(row["visibility"], VISIBILITY_GENERAL)
		self.assertIsNone(row["discussion"])

	def test_lists_comment_drafts_with_their_parent_discussion(self):
		"""A reply draft stores only its text and a reference, so the list resolves the parent
		discussion's title and space here — without them the row is unrenderable and unroutable."""
		discussion = create_discussion("Reply Target", self.space)
		with self.as_user(self.member):
			draft = _insert_draft(
				type="Comment",
				mode="New",
				reference_doctype="GP Discussion",
				reference_name=str(discussion.name),
				content="half-written reply",
			)

			drafts = get_my_drafts()

		self.assertEqual([row["name"] for row in drafts], [draft.name])
		row = drafts[0]
		self.assertEqual(row["kind"], "comment")
		self.assertEqual(row["title"], "Reply Target")
		self.assertEqual(str(row["discussion"]), str(discussion.name))
		self.assertEqual(str(row["space"]), str(self.space.name))
		self.assertEqual(row["space_title"], "My Drafts Space")
		self.assertEqual(str(row["community"]), str(self.community.name))

	def test_hides_a_draft_in_a_space_the_user_can_no_longer_reach(self):
		"""Membership can be revoked after the draft was written. The space lookup is the gate:
		if it stops checking permissions the list leaks the private space's title and hands back
		a route the user cannot open."""
		private_space = create_space("Locked Space", self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		draft = frappe.get_doc(
			doctype="GP Draft",
			type="Discussion",
			mode="New",
			title="Written before I lost access",
			content="body",
			project=private_space.name,
		).insert(ignore_permissions=True)
		set_owner(draft, self.member)

		with self.as_user(self.member):
			drafts = get_my_drafts()

		self.assertEqual(drafts, [])

	def test_marks_a_draft_with_no_space_as_public(self):
		"""A new post drafted before a space is chosen has no space at all. Defaulting it to
		private would put a lock badge on a draft nobody has restricted."""
		with self.as_user(self.member):
			_insert_draft(type="Discussion", mode="New", title="No space yet", content="body")

			drafts = get_my_drafts()

		row = drafts[0]
		self.assertIsNone(row["space"])
		self.assertIsNone(row["space_title"])
		self.assertIsNone(row["community"])
		self.assertEqual(row["visibility"], VISIBILITY_GENERAL)

	def test_the_list_collapses_duplicate_reply_drafts_without_deleting_them(self):
		"""One row per reply on the list path, but the stale sibling stays on disk.

		get_my_drafts is a GET so the Drafts page can be a useList, and Frappe rolls a GET
		back — a delete here would look like cleanup and change nothing. The
		delete lives on find_my_draft, which runs when that reply composer next opens
		(test_duplicate_singleton_drafts_self_heal_on_read)."""
		discussion = create_discussion("Duplicate Reply Target", self.space)
		reference = dict(
			type="Comment",
			mode="New",
			reference_doctype="GP Discussion",
			reference_name=str(discussion.name),
		)
		with self.as_user(self.member):
			older = _insert_draft(content="older", **reference)
			newer = _insert_draft(content="newer", **reference)

			drafts = get_my_drafts()

		self.assertEqual([row["name"] for row in drafts], [newer.name])
		self.assertTrue(frappe.db.exists("GP Draft", older.name))


class TestClientNamedDrafts(GameplanTestCase):
	"""A draft is saved under the name its client gave it, so it has one name everywhere."""

	NAME = "abcdefghij0123456789"

	def setUp(self):
		super().setUp()
		frappe.set_user(create_member("draft_client@example.com", "Client").name)

	def new_draft(self, name=None, content="Hello"):
		doc = frappe.get_doc(doctype="GP Draft", type="Discussion", mode="New", content=content)
		if name:
			doc.name = name
		return doc.insert()

	def test_a_draft_keeps_the_name_its_client_gave_it(self):
		self.assertEqual(self.new_draft(self.NAME).name, self.NAME)

	def test_a_draft_without_a_client_name_is_named_as_before(self):
		self.assertTrue(frappe.db.exists("GP Draft", self.new_draft().name))

	def test_saving_the_same_name_twice_never_makes_a_second_row(self):
		self.new_draft(self.NAME)
		with self.assertRaises(frappe.DuplicateEntryError):
			self.new_draft(self.NAME, content="again")
		self.assertEqual(frappe.db.count("GP Draft", {"name": self.NAME}), 1)

	def test_a_deleted_name_is_never_used_again(self):
		frappe.delete_doc("GP Draft", self.new_draft(self.NAME).name)
		with self.assertRaises(frappe.DoesNotExistError):
			self.new_draft(self.NAME, content="brought back")
		self.assertFalse(frappe.db.exists("GP Draft", self.NAME))

	def test_a_client_name_must_have_the_right_form(self):
		for name in (
			"short",
			"UPPERCASE0123456789A",
			"abcdefghij0123456789x",
			"abcdefghij012345678/",
			12345678901234567890,
		):
			with self.subTest(name=name), self.assertRaises(frappe.ValidationError):
				self.new_draft(name)

	def test_v2_create_checks_client_names_too(self):
		with patch.object(
			frappe.local,
			"form_dict",
			frappe._dict(name=self.NAME, type="Discussion", mode="New", content="Hello"),
		):
			self.assertEqual(create_doc("GP Draft")["name"], self.NAME)
		frappe.delete_doc("GP Draft", self.NAME)
		for name, error in (
			(self.NAME, frappe.DoesNotExistError),
			("NOT-a-client-name", frappe.ValidationError),
		):
			with (
				self.subTest(name=name),
				patch.object(
					frappe.local,
					"form_dict",
					frappe._dict(name=name, type="Discussion", mode="New", content="Retried create"),
				),
				self.assertRaises(error),
			):
				create_doc("GP Draft")
			self.assertFalse(frappe.db.exists("GP Draft", name))


class TestScheduledDrafts(GameplanTestCase):
	"""A scheduled post is a discussion draft with a time on it; `publish_due_drafts` turns
	it into a discussion, as its author, once that time has passed."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Schedule Community", members=[self.member])
		self.space = create_space("Schedule Space", self.community)
		with self.as_user(self.member):
			self.draft = _insert_draft(
				type="Discussion",
				mode="New",
				title="Later",
				content="<p>later body</p>",
				project=self.space.name,
			)

	def test_the_owner_can_schedule_a_future_time(self):
		later = add_to_date(now_datetime(), hours=1)
		with self.as_user(self.member):
			schedule_draft(self.draft.name, later)
		self.assertEqual(
			get_datetime(frappe.db.get_value("GP Draft", self.draft.name, "scheduled_at")).replace(
				microsecond=0
			),
			later.replace(microsecond=0),
		)

	def test_a_past_time_is_refused(self):
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			schedule_draft(self.draft.name, add_to_date(now_datetime(), minutes=-1))

	def test_a_draft_without_a_title_or_space_cannot_be_scheduled(self):
		with self.as_user(self.member):
			bare = _insert_draft(type="Discussion", mode="New", content="<p>x</p>")
			with self.assertRaises(frappe.ValidationError):
				schedule_draft(bare.name, add_to_date(now_datetime(), hours=1))

	def test_only_the_owner_can_schedule(self):
		with self.as_user(self.second_member), self.assertRaises(frappe.ValidationError):
			schedule_draft(self.draft.name, add_to_date(now_datetime(), hours=1))

	def test_unschedule_clears_the_time(self):
		with self.as_user(self.member):
			schedule_draft(self.draft.name, add_to_date(now_datetime(), hours=1))
			unschedule_draft(self.draft.name)
		self.assertIsNone(frappe.db.get_value("GP Draft", self.draft.name, "scheduled_at"))

	def test_an_unscheduled_draft_is_never_touched(self):
		publish_due_drafts()
		self.assertTrue(frappe.db.exists("GP Draft", self.draft.name))
		self.assertFalse(frappe.db.exists("GP Discussion", {"title": "Later"}))

	def test_nothing_happens_before_the_time(self):
		with self.as_user(self.member):
			schedule_draft(self.draft.name, add_to_date(now_datetime(), hours=1))
		publish_due_drafts()
		self.assertTrue(frappe.db.exists("GP Draft", self.draft.name))
		self.assertFalse(frappe.db.exists("GP Discussion", {"title": "Later"}))

	def test_a_due_draft_is_published_as_its_author(self):
		frappe.db.set_value(
			"GP Draft", self.draft.name, "scheduled_at", add_to_date(now_datetime(), minutes=-1)
		)
		publish_due_drafts()
		discussion = frappe.get_doc("GP Discussion", {"title": "Later"})
		self.assertEqual(discussion.owner, self.member.name)
		self.assertEqual(str(discussion.project), str(self.space.name))
		self.assertIn("later body", discussion.content)
		self.assertFalse(frappe.db.exists("GP Draft", self.draft.name))
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_draft_that_cannot_be_published_keeps_its_content_and_loses_its_time(self):
		frappe.db.set_value(
			"GP Draft", self.draft.name, "scheduled_at", add_to_date(now_datetime(), minutes=-1)
		)
		self.space.reload()
		self.space.members = []
		self.space.visibility = VISIBILITY_MEMBER_ACCESS
		self.space.save(ignore_permissions=True)
		with patch("frappe.log_error") as log_error:
			publish_due_drafts()
		self.assertTrue(
			any("could not be published" in str(c.kwargs.get("title", "")) for c in log_error.call_args_list)
		)
		self.assertTrue(frappe.db.exists("GP Draft", self.draft.name))
		self.assertIsNone(frappe.db.get_value("GP Draft", self.draft.name, "scheduled_at"))
		self.assertFalse(frappe.db.exists("GP Discussion", {"title": "Later"}))
		self.assertEqual(frappe.session.user, "Administrator")

	def _publish_with_stale_due_row(self):
		stale = [frappe._dict(name=self.draft.name, owner=self.member.name)]
		with patch("gameplan.gameplan.doctype.gp_draft.gp_draft.frappe.get_all", return_value=stale):
			publish_due_drafts()

	def test_a_draft_unscheduled_after_the_due_query_is_not_published(self):
		self._publish_with_stale_due_row()
		self.assertTrue(frappe.db.exists("GP Draft", self.draft.name))
		self.assertFalse(frappe.db.exists("GP Discussion", {"title": "Later"}))

	def test_a_draft_rescheduled_after_the_due_query_is_not_published(self):
		later = add_to_date(now_datetime(), hours=1)
		frappe.db.set_value("GP Draft", self.draft.name, "scheduled_at", later)
		self._publish_with_stale_due_row()
		self.assertTrue(frappe.db.exists("GP Draft", self.draft.name))
		self.assertFalse(frappe.db.exists("GP Discussion", {"title": "Later"}))
		self.assertEqual(
			get_datetime(frappe.db.get_value("GP Draft", self.draft.name, "scheduled_at")).replace(
				microsecond=0
			),
			later.replace(microsecond=0),
		)

	def test_my_drafts_carries_the_time(self):
		later = add_to_date(now_datetime(), hours=1)
		with self.as_user(self.member):
			schedule_draft(self.draft.name, later)
			row = next(d for d in get_my_drafts() if d["name"] == self.draft.name)
		self.assertIsNotNone(row["scheduled_at"])
