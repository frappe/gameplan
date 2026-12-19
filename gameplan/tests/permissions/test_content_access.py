# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Content permission cases the matrix cannot express.

test_permission_matrix.py walks saved content that lives in a space. Two things
fall outside that shape and are covered here:

- **Personal content** (a page or task with no space) is owner-only, and never
  inherits anything from a community. A comment someone else wrote on a personal
  task can be read and reacted to by the task's owner, but not deleted.
- **Unsaved content**, which is the surface the create-time gate runs against:
  the per-doctype `has_permission` hooks are called with a doc that has no name
  yet, so they must resolve the space from the in-memory field alone.
"""

import frappe

from gameplan.gameplan.doctype.gp_comment.gp_comment import has_permission as comment_has_permission
from gameplan.gameplan.doctype.gp_discussion.gp_discussion import (
	has_permission as discussion_has_permission,
)
from gameplan.gameplan.doctype.gp_page.gp_page import has_permission as page_has_permission
from gameplan.gameplan.doctype.gp_task.gp_task import has_permission as task_has_permission
from gameplan.permissions import users_who_can_view_content
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_page,
	create_space,
	create_task,
	grant_guest_access,
)
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


class TestPersonalContent(GameplanTestCase):
	def test_private_page_is_owner_only_and_space_page_inherits_space(self):
		community = create_community("Page Permission Community", members=[self.member, self.second_member])
		private_space = create_space(
			"Page Private Space", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		private_page = create_page("Private Page", owner=self.member)
		space_page = create_page("Space Page", private_space, owner=self.member)

		# No space: only the owner, whatever the community says.
		self.assert_allowed(private_page, "read", self.member)
		self.assert_not_allowed(private_page, "read", self.second_member)
		# In a space: visibility is the space's, not the owner's.
		self.assert_allowed(space_page, "read", self.member)
		self.assert_not_allowed(space_page, "read", self.second_member)

	def test_a_global_admin_can_still_moderate_personal_content(self):
		"""Owner-only stops at the global admin, who has to be able to moderate anything.

		Space-less content is the one shape with no space to inherit that from, so the
		admin exemption has to be spelled out in can_view_content itself.
		"""
		page = create_page("Moderated Private Page", owner=self.member)

		for action in ("read", "write", "delete"):
			with self.subTest(action=action):
				self.assert_allowed(page, action, self.admin)
				self.assert_not_allowed(page, action, self.second_member)

	def test_page_edits_are_checked_when_the_page_is_saved(self):
		community = create_community("Page Edit Community", members=[self.member, self.second_member])
		space = create_space(
			"Page Edit Space",
			community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		grant_guest_access(self.guest, space)
		with self.as_user(self.member):
			private_page = frappe.get_doc(doctype="GP Page", title="Notes", content="<p>Mine</p>").insert()
		with self.as_user(self.second_member):
			space_page = frappe.get_doc(
				doctype="GP Page", title="Handbook", project=space.name, content="<p>Shared</p>"
			).insert()
		self.assertIsNone(private_page.project)
		self.assertEqual(private_page.owner, self.member.name)
		self.assertEqual(str(space_page.project), str(space.name))

		for page, user, allowed in (
			(private_page, self.member, True),
			(private_page, self.admin, True),
			(private_page, self.second_member, False),
			(space_page, self.member, True),
			(space_page, self.guest, False),
		):
			content = f"<p>Edited by {user.name}</p>"
			with self.subTest(page=page.title, user=user.name), self.as_user(user):
				doc = frappe.get_doc("GP Page", page.name)
				doc.content = content
				if allowed:
					doc.save()
				else:
					with self.assertRaises(frappe.PermissionError):
						doc.save()
			stored = frappe.db.get_value("GP Page", page.name, "content")
			self.assertEqual(stored == content, allowed)

	def test_the_owner_of_a_personal_task_may_react_to_but_not_delete_a_comment_on_it(self):
		task = create_task("Personal task with a comment", owner=self.member)
		comment = create_comment(task, content="Written by the admin", owner=self.admin)

		self.assert_allowed(comment, "read", self.member)
		# `write` is what react() checks.
		self.assert_allowed(comment, "write", self.member)
		self.assert_not_allowed(comment, "delete", self.member)
		for action in ("read", "write"):
			self.assert_not_allowed(comment, action, self.second_member)

	def test_the_evaluated_permission_dict_survives_the_content_hooks(self):
		"""frappe.permissions.get_doc_permissions calls each hook with ptype=None.

		It is reachable over HTTP (frappe.client.get_doc_permissions, and desk form load),
		and a falsy answer there collapses the whole dict to `{None: 0}`: the document
		reads as having no permissions at all.
		"""
		community = create_community("Permission Dict Community", members=[self.member])
		discussion = create_discussion(
			"Permission dict", create_space("Dict Space", community), owner=self.member
		)

		for doc in (discussion, create_page("Permission dict page", owner=self.member)):
			with self.subTest(doctype=doc.doctype):
				permissions = frappe.permissions.get_doc_permissions(doc, user=self.member.name)
				self.assertTrue(permissions.get("read"))
				self.assertTrue(permissions.get("write"))


class TestContentAudience(GameplanTestCase):
	"""users_who_can_view_content resolves a whole audience in one pass — the @everyone
	fan-out and the digest audience. Its answer has to be can_view_content's answer: a
	user in it gets a notification carrying the content's title and a link to it, so
	anyone who lands in it wrongly is handed something they cannot open.
	"""

	def test_a_public_space_audience_reaches_beyond_the_community_membership(self):
		"""A public space in a public community is open to every member of the site.

		Only guests are the exception: their access is a per-space grant, never the
		"public" default.
		"""
		community = create_community("Audience Community", members=[self.member])
		space = create_space("Audience Space", community)
		discussion = create_discussion("Audience thread", space, owner=self.member)

		audience = users_who_can_view_content(
			# second_member is in no community at all; the duplicate and the ungranted
			# guest are the docstring's other two contracts.
			[self.member.name, self.second_member.name, self.member.name, self.guest.name],
			discussion,
		)

		self.assertEqual(audience, [self.member.name, self.second_member.name])


class TestUnsavedContent(GameplanTestCase):
	"""The doctype hooks run before a doc has a name — they must still resolve the space."""

	# `write` is asserted alongside `read` because the create-time gate is a write check
	# in practice: the client saves a new doc, and it is `write` that the generic save
	# path consults once the doctype hook has resolved the space.
	ACTIONS = ("read", "write")

	def setUp(self):
		super().setUp()
		self.community = create_community("Unsaved Content Community", members=[self.member])
		self.space = create_space("Unsaved Content Space", self.community)
		self.discussion = create_discussion("Unsaved Content Discussion", self.space, owner=self.member)

	def _unsaved(self, doctype, **values):
		doc = frappe.new_doc(doctype)
		doc.update(values)
		return doc

	def _unsaved_content(self):
		return {
			# GP Discussion has its own hook (hooks.py) and its own create gate, so it has
			# to be exercised here too: a regression letting an ungranted guest create a
			# discussion would otherwise ship green.
			"GP Discussion": (
				discussion_has_permission,
				self._unsaved("GP Discussion", title="A discussion", project=self.space.name),
			),
			"GP Comment": (
				comment_has_permission,
				self._unsaved(
					"GP Comment",
					reference_doctype="GP Discussion",
					reference_name=self.discussion.name,
					content="A comment",
				),
			),
			"GP Page": (
				page_has_permission,
				self._unsaved("GP Page", title="A page", project=self.space.name),
			),
			"GP Task": (
				task_has_permission,
				self._unsaved("GP Task", title="A task", project=self.space.name),
			),
		}

	def test_member_can_read_and_write_unsaved_content_in_a_visible_space(self):
		for doctype, (has_permission, doc) in self._unsaved_content().items():
			for action in self.ACTIONS:
				with self.subTest(doctype=doctype, action=action):
					self.assertTrue(has_permission(doc, action, self.member.name))

	def test_guest_can_reach_unsaved_content_only_in_a_granted_space(self):
		for doctype, (has_permission, doc) in self._unsaved_content().items():
			for action in self.ACTIONS:
				with self.subTest(doctype=doctype, action=action, granted=False):
					self.assertFalse(has_permission(doc, action, self.guest.name))

		grant_guest_access(self.guest, self.space)

		for doctype, (has_permission, doc) in self._unsaved_content().items():
			for action in self.ACTIONS:
				with self.subTest(doctype=doctype, action=action, granted=True):
					self.assertTrue(has_permission(doc, action, self.guest.name))

	def test_a_granted_guest_may_only_create_discussions_and_comments(self):
		"""Reaching a space is not permission to create everything in it.

		`write` is deliberately permissive for a granted guest (it is what lets them
		react and reply), so the doctype-level restriction lives in the `create` check:
		a guest starts discussions and adds comments and polls, never pages or tasks.
		"""
		grant_guest_access(self.guest, self.space)

		for doctype, (has_permission, doc) in self._unsaved_content().items():
			with self.subTest(doctype=doctype):
				self.assertEqual(
					bool(has_permission(doc, "create", self.guest.name)),
					doctype in {"GP Discussion", "GP Comment"},
				)

	def test_a_member_can_create_every_kind_of_content_in_a_visible_space(self):
		for doctype, (has_permission, doc) in self._unsaved_content().items():
			with self.subTest(doctype=doctype):
				self.assertTrue(has_permission(doc, "create", self.member.name))
