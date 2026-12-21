# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Who creates, manages and finds communities and spaces.

Who can *see* each community/space tier pair is walked exhaustively in test_resolver.py,
and the content inside a space in test_permission_matrix.py. This file covers the rules
around them: who manages a container, and whether every list, feed and search path
honours the same visibility as the resolver.
"""

import frappe

from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.permissions import apply_accessible_project_filter, bookmark_has_permission
from gameplan.search_sqlite import GameplanSearch
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_page,
	create_poll,
	create_space,
	create_task,
)
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


class TestCommunityCreation(GameplanTestCase):
	def test_community_creator_becomes_community_admin(self):
		with self.as_user(self.member):
			community = frappe.get_doc(doctype="GP Team", title="Creator Admin Community").insert()

		community.reload()
		self.assertTrue(any(row.user == self.member.name and row.is_admin for row in community.members))


class TestPermissionAwareQueries(GameplanTestCase):
	def test_every_query_path_hides_a_public_space_in_a_private_community(self):
		community = create_community(
			"Private Parent Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		space = create_space("Public Child Space", community)
		hidden = create_discussion("Hidden Feed Discussion", space, owner=self.member)
		open_space = create_space("Open Space", create_community("Open Community"))

		for user, visible in ((self.member, True), (self.second_member, False)):
			with self.subTest(user=user.name), self.as_user(user):
				spaces = {
					str(row.name)
					for row in get_client_list(
						doctype="GP Project",
						fields=["name", "visibility", "team.title as team_title"],
						limit=0,
					)
				}
				self.assertIn(str(open_space.name), spaces)
				self.assertEqual(str(space.name) in spaces, visible)
				self.assertEqual(
					str(space.name)
					in {str(n) for n in frappe.get_list("GP Project", pluck="name", limit_page_length=0)},
					visible,
				)
				self.assertEqual(hidden.name in {row.name for row in get_discussions(limit=20)}, visible)
				self.assertEqual(str(space.name) in GameplanSearch()._get_accessible_projects(), visible)


class TestContainerManagement(GameplanTestCase):
	"""Who may EDIT or DELETE a community/space, as opposed to merely see it.

	The rest of this file (and the permission matrix) asks who can *read* what. This asks
	who can destroy it, which is where a regression costs the most: deleting a community
	takes every space, discussion and comment under it along with it.
	"""

	def setUp(self):
		super().setUp()
		self.community_admin = create_member("container_admin@example.com", "Container Admin")
		self.community = create_community(
			"Container Community",
			members=[self.member, self.second_member],
			admins=[self.community_admin],
		)
		self.public_space = create_space("Container Public Space", self.community)
		self.private_space = create_space(
			"Container Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)

	def test_community_admins_manage_the_community_and_its_public_spaces_and_members_their_private_one(self):
		everyone = (self.admin, self.community_admin, self.member, self.second_member, self.outsider)
		for doc, managers in (
			(self.community, (self.admin, self.community_admin)),
			(self.public_space, (self.admin, self.community_admin)),
			# Space membership REPLACES the community-admin rule here rather than adding to
			# it: the community admin is not in this space, so it is not theirs to manage.
			(self.private_space, (self.admin, self.member)),
		):
			for action in ("write", "delete"):
				for user in everyone:
					with self.subTest(doc=doc.title, action=action, user=user.name):
						self.assert_permission(doc, action, user, user.name in {m.name for m in managers})

	def test_a_member_may_create_a_space_in_a_community_they_can_see(self):
		"""Creating a space is not managing one — any member may start one.

		Asserted through a real insert because that is the only path that runs the
		create branch of project_has_permission.
		"""
		with self.as_user(self.member):
			space = frappe.get_doc(
				doctype="GP Project", title="Member Created Space", team=self.community.name
			).insert()

		self.assertTrue(space.name)


class TestPermissionQueriesUseTheGivenUser(GameplanTestCase):
	"""Permission filters must answer for the user they are HANDED, not the session user.

	Every list and feed in the app runs inside the session of the user being served, so a
	filter that quietly fell back to `frappe.session.user` would still look correct there.
	What breaks is the code that serves one user from another's session: the weekly digest
	builds each recipient's query while the scheduler runs as Administrator
	(email_digest.get_unread_discussions). There the fallback does not merely pick the
	wrong user — it picks a global admin, and a global admin is exempt from every content
	filter, so the recipient's digest would be built from the whole site.

	The test therefore stays in the Administrator session on purpose.
	"""

	def test_queries_built_in_the_administrator_session_answer_for_the_given_user(self):
		self.assertEqual(frappe.session.user, "Administrator", "the session must not be the served user")
		open_space = create_space(
			"Open Query Space", create_community("Open Query Community", members=[self.second_member])
		)
		visible = create_discussion("Visible Query Discussion", open_space, owner=self.second_member)
		closed_space = create_space(
			"Closed Query Space",
			create_community(
				"Closed Query Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
			),
		)
		hidden = create_discussion("Hidden Query Discussion", closed_space, owner=self.member)
		hidden_content = [
			create_comment(hidden, owner=self.member),
			create_task("Hidden Query Task", closed_space, owner=self.member),
			create_page("Hidden Query Page", closed_space, owner=self.member),
			create_page("Hidden Query Personal Page", owner=self.member),
			create_poll("Hidden Query Poll", hidden, owner=self.member),
		]
		bookmark = frappe.get_doc(
			doctype="GP Bookmark", user=self.member.name, discussion=visible.name
		).insert(ignore_permissions=True)
		draft = frappe.get_doc(doctype="GP Draft", title="Query Draft", content="Draft").insert(
			ignore_permissions=True
		)
		frappe.db.set_value("GP Draft", draft.name, "owner", self.member.name, update_modified=False)

		def listed(doctype, user):
			return {
				str(name) for name in frappe.get_list(doctype, pluck="name", limit_page_length=0, user=user)
			}

		def digest(user):
			"""The digest's query shape: built for `user` from someone else's session."""
			Discussion = frappe.qb.DocType("GP Discussion")
			query = apply_accessible_project_filter(
				frappe.qb.from_(Discussion).select(Discussion.name), Discussion.project, user
			)
			return {str(row[0]) for row in query.run()}

		for path, discussions in (
			("get_list", lambda user: listed("GP Discussion", user)),
			("digest", digest),
		):
			with self.subTest(path=path):
				self.assertIn(str(visible.name), discussions(self.second_member.name))
				self.assertNotIn(str(hidden.name), discussions(self.second_member.name))
				# A global admin is exempt from the shared content filters.
				self.assertIn(str(hidden.name), discussions(self.admin.name))

		for doc in hidden_content:
			for user, visible_to_user in (
				(self.member, True),
				(self.second_member, False),
				(self.admin, True),
			):
				with self.subTest(doctype=doc.doctype, title=doc.get("title"), user=user.name):
					self.assertEqual(str(doc.name) in listed(doc.doctype, user.name), visible_to_user)

		# Personal rows stay with their owner, with no global-admin exception.
		for row in (bookmark, draft):
			with self.subTest(doctype=row.doctype):
				self.assertIn(str(row.name), listed(row.doctype, self.member.name))
				self.assertNotIn(str(row.name), listed(row.doctype, self.second_member.name))
				self.assertNotIn(str(row.name), listed(row.doctype, self.admin.name))
		self.assertIs(bookmark_has_permission(bookmark, "read", self.member.name), True)
		self.assertIs(bookmark_has_permission(bookmark, "read", self.second_member.name), False)
		self.assertIs(bookmark_has_permission(bookmark, "read", self.admin.name), False)
