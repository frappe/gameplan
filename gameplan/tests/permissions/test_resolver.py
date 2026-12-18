# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Compare document, list, and batched audience permissions against an independent tier matrix."""

from time import perf_counter
from unittest.mock import patch

import frappe

import gameplan
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.per_user_state import (
	discussion_visit_query_conditions,
	notification_has_permission,
	notification_query_conditions,
	pinned_project_has_permission,
	project_visit_query_conditions,
)
from gameplan.permissions import (
	accessible_project_query,
	accessible_team_query,
	bookmark_has_permission,
	bookmark_query_conditions,
	can_create_content,
	can_delete_content,
	can_edit_content,
	can_interact_with_content,
	can_invite_guest,
	can_manage_community,
	can_manage_space,
	can_view_community,
	can_view_content,
	can_view_space,
	can_write_content,
	draft_query_conditions,
	get_audience_roles,
	users_who_can_view_content,
	users_who_can_view_space,
)
from gameplan.realtime import UNREAD_COUNTS_CHANGED
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_guest,
	create_space,
	create_task,
	create_visibility_matrix,
	grant_guest_access,
)
from gameplan.tests.fixtures import public_access as switch
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC

ANONYMOUS = "Guest"


def listed_spaces(user):
	return {str(name) for name in accessible_project_query(user).run(pluck=True)}


def listed_communities(user):
	return set(accessible_team_query(user).run(pluck=True))


class TestResolver(GameplanTestCase):
	"""Every tier combination, archived cases, write denials, and batched audience scaling."""

	def setUp(self):
		super().setUp()
		self.granted_guest = create_guest("granted-guest@example.com", "Granted Guest")
		self.users = {
			"anonymous": ANONYMOUS,
			"guest": self.guest.name,
			"granted guest": self.granted_guest.name,
			"member": self.member.name,
			"outsider": self.outsider.name,
			"admin": self.admin.name,
		}
		self.spaces = list(
			create_visibility_matrix(
				"Resolver", community_members=[self.member], space_members=[self.member]
			).values()
		)
		self.communities = {space.team: frappe.get_doc("GP Team", space.team) for space in self.spaces}
		for space in self.spaces:
			grant_guest_access(self.granted_guest, space)

		archived_comm = create_community(
			"Resolver Archived Community", visibility=VISIBILITY_GENERAL, members=[self.member]
		)
		archived_comm_space = create_space(
			"Resolver In Archived Community", archived_comm, visibility=VISIBILITY_PUBLIC
		)
		pub_comm = next(c for c in self.communities.values() if c.visibility == VISIBILITY_GENERAL)
		archived_space = create_space("Resolver Archived Space", pub_comm, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.admin):
			frappe.get_doc("GP Team", archived_comm.name).archive()
			frappe.get_doc("GP Project", archived_space.name).archive()
		self.communities[archived_comm.name] = frappe.get_doc("GP Team", archived_comm.name)
		self.spaces = [
			frappe.get_doc("GP Project", s.name) for s in (*self.spaces, archived_comm_space, archived_space)
		]

	def expected_space_access(self, kind, space, switch_on):
		community = self.communities[space.team]
		public = (
			switch_on
			and space.visibility == VISIBILITY_PUBLIC
			and community.visibility == VISIBILITY_GENERAL
			and not space.archived_at
			and not community.archived_at
		)
		if kind == "admin" or public:
			return True
		if kind in ("anonymous", "guest"):
			return False
		if kind == "granted guest":
			return frappe.db.exists(
				"GP Guest Access", {"user": self.granted_guest.name, "project": space.name}
			)
		if VISIBILITY_MEMBER_ACCESS in (space.visibility, community.visibility):
			return kind == "member"
		return True

	def expected_community_access(self, kind, community, switch_on):
		public = (
			switch_on
			and community.visibility == VISIBILITY_GENERAL
			and not community.archived_at
			and any(
				s.team == community.name and s.visibility == VISIBILITY_PUBLIC and not s.archived_at
				for s in self.spaces
			)
		)
		if kind == "admin" or public:
			return True
		if kind in ("anonymous", "guest"):
			return False
		if kind == "granted guest":
			spaces = frappe.get_all("GP Project", filters={"team": community.name}, pluck="name")
			return bool(
				spaces
				and frappe.db.exists(
					"GP Guest Access", {"user": self.granted_guest.name, "project": ["in", spaces]}
				)
			)
		return kind == "member" if community.visibility == VISIBILITY_MEMBER_ACCESS else True

	def test_space_and_community_access_matrix_and_role_layer(self):
		for switch_on in (True, False):
			with switch(switch_on):
				for kind, user in self.users.items():
					spaces, comms = listed_spaces(user), listed_communities(user)
					if not switch_on and kind == "anonymous":
						self.assertEqual(spaces, set())
					for space in self.spaces:
						with self.subTest(switch=switch_on, user=kind, space=space.title):
							expected = bool(self.expected_space_access(kind, space, switch_on))
							self.assertEqual(can_view_space(user, space.name), expected)
							self.assertEqual(str(space.name) in spaces, expected)
							self.assertEqual(user in users_who_can_view_space([user], space.name), expected)
					for community in self.communities.values():
						with self.subTest(switch=switch_on, user=kind, community=community.title):
							expected = bool(self.expected_community_access(kind, community, switch_on))
							self.assertEqual(can_view_community(user, community.name), expected)
							self.assertEqual(community.name in comms, expected)

		public = next(
			s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_PUBLIC}"
		)
		general = next(
			s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_GENERAL}"
		)
		pub_disc = create_discussion("Resolver Public Discussion", public, owner=self.member)
		gen_disc = create_discussion("Resolver General Discussion", general, owner=self.member)
		with switch(True):
			self.assert_allowed(pub_disc, "read", ANONYMOUS)
			self.assert_allowed(public, "read", ANONYMOUS)
			self.assert_not_allowed(gen_disc, "read", ANONYMOUS)
		with switch(False):
			self.assert_not_allowed(pub_disc, "read", ANONYMOUS)

	def test_anonymous_write_rules_and_personal_rows_stay_closed(self):
		self.assertTrue(gameplan.is_anonymous(ANONYMOUS))
		public = next(
			s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_PUBLIC}"
		)
		community = self.communities[public.team]
		discussion = create_discussion("Resolver Write Discussion", public, owner=self.member)
		comment = create_comment(discussion, owner=self.member)
		new_comment = frappe.get_doc(
			doctype="GP Comment", reference_doctype="GP Discussion", reference_name=discussion.name
		)
		with switch(True):
			self.assertTrue(can_view_content(ANONYMOUS, discussion))
			for rule, doc in (
				(can_create_content, new_comment),
				(can_interact_with_content, discussion),
				(can_write_content, discussion),
				(can_edit_content, comment),
				(can_delete_content, comment),
				(can_manage_space, public),
				(can_manage_community, community),
				(can_invite_guest, public),
			):
				with self.subTest(rule=rule.__name__):
					self.assertFalse(rule(ANONYMOUS, doc))

		for conditions in (
			draft_query_conditions,
			bookmark_query_conditions,
			notification_query_conditions,
			project_visit_query_conditions,
			discussion_visit_query_conditions,
		):
			with self.subTest(conditions=conditions.__name__):
				self.assertEqual(conditions(ANONYMOUS), "1=0")

		bookmark = frappe.get_doc(doctype="GP Bookmark", user=ANONYMOUS, discussion=discussion.name)
		notification = frappe.get_doc(doctype="GP Notification", to_user=ANONYMOUS)
		pin = frappe.get_doc(doctype="GP Pinned Project", user=ANONYMOUS, project=public.name)
		self.assertFalse(bookmark_has_permission(bookmark, "read", ANONYMOUS))
		self.assertFalse(notification_has_permission(notification, "read", ANONYMOUS))
		for ptype in ("create", "read", "delete"):
			self.assertFalse(pinned_project_has_permission(pin, ptype, ANONYMOUS))


class TestAudienceScaling(GameplanTestCase):
	def test_batched_audience_and_unread_rules_match_scalar_without_per_user_role_reads(self):
		community = create_community("Audience", members=[self.member])
		private = create_space(
			"Members", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		general = create_space("General", community)
		users = [
			self.member.name,
			self.second_member.name,
			self.admin.name,
			self.guest.name,
			ANONYMOUS,
			"Administrator",
		]
		expected_space = [u for u in users if can_view_space(u, private.name)]
		page = frappe.get_doc(doctype="GP Page", title="Personal", content="Private", owner=self.member.name)
		expected_page = [u for u in users if can_view_content(u, page)]
		with patch.object(frappe, "get_roles", side_effect=AssertionError("Per-user role lookup")):
			self.assertEqual(users_who_can_view_space(users, private.name), expected_space)
			self.assertEqual(users_who_can_view_content(users, page), expected_page)
			self.assertIn(self.member.name, GPUnreadRecord._get_project_members(general.name))

		guest_owned = frappe.get_doc(doctype="GP Page", title="Personal", content="Private", owner=ANONYMOUS)
		self.assertEqual(users_who_can_view_content([ANONYMOUS], guest_owned), [])

		# Private community outsiders get no unread records or realtime events.
		priv_comm = create_community(
			"Private unread", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		priv_comm_space = create_space("General", priv_comm)
		with self.as_user(self.member), patch("frappe.realtime.publish_realtime") as publish:
			disc = frappe.get_doc(
				doctype="GP Discussion", title="Private topic", project=priv_comm_space.name, content="Body"
			).insert()
		self.assertFalse(
			frappe.db.exists("GP Unread Record", {"discussion": disc.name, "user": self.outsider.name})
		)
		self.assertNotIn(
			self.outsider.name,
			[
				c.kwargs.get("user")
				for c in publish.call_args_list
				if c.args and c.args[0] == UNREAD_COUNTS_CHANGED
			],
		)

		# Anonymous cannot enter task comment audiences even in a Public space.
		with switch(True):
			pub_space = create_space("Public task Space", community, visibility=VISIBILITY_PUBLIC)
			task = create_task("Private task", pub_space, owner=self.member)
			reply = frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Task",
				reference_name=task.name,
				content="Private reply",
			)
			self.assertFalse(can_view_content(ANONYMOUS, reply))
			self.assertEqual(users_who_can_view_content([ANONYMOUS], reply), [])

		# Role precedence and System Managers match scalar rules.
		self.guest.add_roles("Gameplan Member")
		self.second_member.add_roles("System Manager", "Gameplan Guest")
		check_users = [self.guest.name, self.second_member.name, ANONYMOUS, "Administrator"]
		self.assertEqual(
			users_who_can_view_space(check_users, general.name),
			[u for u in check_users if can_view_space(u, general.name)],
		)

	def test_large_community_preview_has_no_per_recipient_role_reads(self):
		community = create_community("Large audience", members=[self.member])
		for index in range(18):
			create_space(f"Audience {index}", community)
		users = [self.member.name, self.admin.name, self.guest.name]
		roles = {u: frappe.get_roles(u) for u in users}
		users += [f"scale_{i}@example.test" for i in range(32146)]
		lookups = 0

		def counted_roles(user=None):
			nonlocal lookups
			lookups += 1
			return roles.get(user, ["Gameplan Member"])

		with (
			self.as_user("Administrator"),
			patch("gameplan.visibility.gameplan_users", return_value=users),
			patch.object(frappe, "get_roles", new=counted_roles),
			patch("gameplan.permissions.get_audience_roles", wraps=get_audience_roles) as roles_query,
		):
			started = perf_counter()
			impact = community.get_visibility_change_impact(VISIBILITY_MEMBER_ACCESS)
			elapsed = perf_counter() - started
		print(f"Visibility preview: {len(users)} candidates, 19 Spaces, {lookups} role reads, {elapsed:.3f}s")
		self.assertEqual((lookups, roles_query.call_count, impact["users_losing_access"]), (0, 1, 32146))
		self.assertEqual(frappe.db.get_value("GP Team", community.name, "visibility"), "General")
