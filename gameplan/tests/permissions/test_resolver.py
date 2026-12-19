# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Compare document, list, and batched audience permissions against an independent tier matrix."""

from time import perf_counter
from unittest.mock import patch

import frappe

import gameplan
from gameplan import per_user_state as pus
from gameplan import permissions as perms
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.realtime import UNREAD_COUNTS_CHANGED
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import public_access as switch
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC

ANONYMOUS = "Guest"


class TestResolver(GameplanTestCase):
	"""Every tier combination, archived cases, write denials, and batched audience scaling."""

	def setUp(self):
		super().setUp()
		self.granted_guest = fx.create_guest("granted-guest@example.com", "Granted Guest")
		self.users = {
			"anonymous": ANONYMOUS,
			"guest": self.guest.name,
			"granted guest": self.granted_guest.name,
			"member": self.member.name,
			"outsider": self.outsider.name,
			"admin": self.admin.name,
		}
		matrix = fx.create_visibility_matrix(
			"Resolver", community_members=[self.member], space_members=[self.member]
		)
		spaces = list(matrix.values())
		self.communities = {s.team: frappe.get_doc("GP Team", s.team) for s in spaces}
		for s in spaces:
			fx.grant_guest_access(self.granted_guest, s)
		arch_comm = fx.create_community(
			"Resolver Archived Community", visibility=VISIBILITY_GENERAL, members=[self.member]
		)
		arch_comm_space = fx.create_space(
			"Resolver In Archived Community", arch_comm, visibility=VISIBILITY_PUBLIC
		)
		pub_comm = next(c for c in self.communities.values() if c.visibility == VISIBILITY_GENERAL)
		arch_space = fx.create_space("Resolver Archived Space", pub_comm, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.admin):
			frappe.get_doc("GP Team", arch_comm.name).archive()
			frappe.get_doc("GP Project", arch_space.name).archive()
		self.communities[arch_comm.name] = frappe.get_doc("GP Team", arch_comm.name)
		self.spaces = [frappe.get_doc("GP Project", s.name) for s in (*spaces, arch_comm_space, arch_space)]

	def expected_space(self, kind, space, on):
		c = self.communities[space.team]
		pub = (
			on
			and space.visibility == VISIBILITY_PUBLIC
			and c.visibility == VISIBILITY_GENERAL
			and not (space.archived_at or c.archived_at)
		)
		if kind == "admin" or pub:
			return True
		if kind in ("anonymous", "guest"):
			return False
		if kind == "granted guest":
			return frappe.db.exists(
				"GP Guest Access", {"user": self.granted_guest.name, "project": space.name}
			)
		return kind == "member" if VISIBILITY_MEMBER_ACCESS in (space.visibility, c.visibility) else True

	def expected_comm(self, kind, comm, on):
		pub = (
			on
			and comm.visibility == VISIBILITY_GENERAL
			and not comm.archived_at
			and any(
				s.team == comm.name and s.visibility == VISIBILITY_PUBLIC and not s.archived_at
				for s in self.spaces
			)
		)
		if kind == "admin" or pub:
			return True
		if kind in ("anonymous", "guest"):
			return False
		if kind == "granted guest":
			sp = frappe.get_all("GP Project", filters={"team": comm.name}, pluck="name")
			return bool(
				sp
				and frappe.db.exists(
					"GP Guest Access", {"user": self.granted_guest.name, "project": ["in", sp]}
				)
			)
		return kind == "member" if comm.visibility == VISIBILITY_MEMBER_ACCESS else True

	def test_space_and_community_access_matrix_and_role_layer(self):
		for on in (True, False):
			with switch(on):
				for kind, user in self.users.items():
					sp = {str(n) for n in perms.accessible_project_query(user).run(pluck=True)}
					cm = set(perms.accessible_team_query(user).run(pluck=True))
					if not on and kind == "anonymous":
						self.assertEqual(sp, set())
					for s in self.spaces:
						exp = bool(self.expected_space(kind, s, on))
						with self.subTest(on=on, user=kind, space=s.title):
							self.assertEqual(
								(
									perms.can_view_space(user, s.name),
									str(s.name) in sp,
									user in perms.users_who_can_view_space([user], s.name),
								),
								(exp, exp, exp),
							)
					for c in self.communities.values():
						exp = bool(self.expected_comm(kind, c, on))
						with self.subTest(on=on, user=kind, comm=c.title):
							self.assertEqual(
								(perms.can_view_community(user, c.name), c.name in cm), (exp, exp)
							)
		pub = next(s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_PUBLIC}")
		gen = next(s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_GENERAL}")
		pub_d = fx.create_discussion("Resolver Public Discussion", pub, owner=self.member)
		gen_d = fx.create_discussion("Resolver General Discussion", gen, owner=self.member)
		with switch(True):
			self.assert_allowed(pub_d, "read", ANONYMOUS)
			self.assert_allowed(pub, "read", ANONYMOUS)
			self.assert_not_allowed(gen_d, "read", ANONYMOUS)
		with switch(False):
			self.assert_not_allowed(pub_d, "read", ANONYMOUS)

	def test_anonymous_write_rules_and_personal_rows_stay_closed(self):
		self.assertTrue(gameplan.is_anonymous(ANONYMOUS))
		pub = next(s for s in self.spaces if s.title == f"Resolver {VISIBILITY_GENERAL}/{VISIBILITY_PUBLIC}")
		disc = fx.create_discussion("Resolver Write Discussion", pub, owner=self.member)
		comm = fx.create_comment(disc, owner=self.member)
		new_c = frappe.get_doc(
			doctype="GP Comment", reference_doctype="GP Discussion", reference_name=disc.name
		)
		with switch(True):
			self.assertTrue(perms.can_view_content(ANONYMOUS, disc))
			for rule, doc in (
				(perms.can_create_content, new_c),
				(perms.can_interact_with_content, disc),
				(perms.can_write_content, disc),
				(perms.can_edit_content, comm),
				(perms.can_delete_content, comm),
				(perms.can_manage_space, pub),
				(perms.can_manage_community, self.communities[pub.team]),
				(perms.can_invite_guest, pub),
			):
				self.assertFalse(rule(ANONYMOUS, doc), rule.__name__)
		for fn in (
			perms.draft_query_conditions,
			perms.bookmark_query_conditions,
			pus.notification_query_conditions,
			pus.project_visit_query_conditions,
			pus.discussion_visit_query_conditions,
		):
			self.assertEqual(fn(ANONYMOUS), "1=0", fn.__name__)
		bm = frappe.get_doc(doctype="GP Bookmark", user=ANONYMOUS, discussion=disc.name)
		nf = frappe.get_doc(doctype="GP Notification", to_user=ANONYMOUS)
		pin = frappe.get_doc(doctype="GP Pinned Project", user=ANONYMOUS, project=pub.name)
		self.assertFalse(perms.bookmark_has_permission(bm, "read", ANONYMOUS))
		self.assertFalse(pus.notification_has_permission(nf, "read", ANONYMOUS))
		for ptype in ("create", "read", "delete"):
			self.assertFalse(pus.pinned_project_has_permission(pin, ptype, ANONYMOUS))


class TestAudienceScaling(GameplanTestCase):
	def test_batched_audience_and_unread_rules_match_scalar_without_per_user_role_reads(self):
		comm = fx.create_community("Audience", members=[self.member])
		priv = fx.create_space("Members", comm, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member])
		gen = fx.create_space("General", comm)
		users = [
			self.member.name,
			self.second_member.name,
			self.admin.name,
			self.guest.name,
			ANONYMOUS,
			"Administrator",
		]
		exp_space = [u for u in users if perms.can_view_space(u, priv.name)]
		page = frappe.get_doc(doctype="GP Page", title="Personal", content="Private", owner=self.member.name)
		exp_page = [u for u in users if perms.can_view_content(u, page)]
		with patch.object(frappe, "get_roles", side_effect=AssertionError("Per-user role lookup")):
			self.assertEqual(perms.users_who_can_view_space(users, priv.name), exp_space)
			self.assertEqual(perms.users_who_can_view_content(users, page), exp_page)
			self.assertIn(self.member.name, GPUnreadRecord._get_project_members(gen.name))
		guest_page = frappe.get_doc(doctype="GP Page", title="Personal", content="Private", owner=ANONYMOUS)
		self.assertEqual(perms.users_who_can_view_content([ANONYMOUS], guest_page), [])

		p_comm = fx.create_community(
			"Private unread", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		p_space = fx.create_space("General", p_comm)
		with self.as_user(self.member), patch("frappe.realtime.publish_realtime") as pub_rt:
			disc = frappe.get_doc(
				doctype="GP Discussion", title="Private topic", project=p_space.name, content="Body"
			).insert()
		self.assertFalse(
			frappe.db.exists("GP Unread Record", {"discussion": disc.name, "user": self.outsider.name})
		)
		self.assertNotIn(
			self.outsider.name,
			[
				c.kwargs.get("user")
				for c in pub_rt.call_args_list
				if c.args and c.args[0] == UNREAD_COUNTS_CHANGED
			],
		)
		with switch(True):
			pub_s = fx.create_space("Public task Space", comm, visibility=VISIBILITY_PUBLIC)
			task = fx.create_task("Private task", pub_s, owner=self.member)
			reply = frappe.get_doc(
				doctype="GP Comment", reference_doctype="GP Task", reference_name=task.name, content="x"
			)
			self.assertFalse(perms.can_view_content(ANONYMOUS, reply))
			self.assertEqual(perms.users_who_can_view_content([ANONYMOUS], reply), [])

		self.restore_users_after_test(self.guest, self.second_member)
		self.guest.add_roles("Gameplan Member")
		self.second_member.add_roles("System Manager", "Gameplan Guest")
		check = [self.guest.name, self.second_member.name, ANONYMOUS, "Administrator"]
		self.assertEqual(
			perms.users_who_can_view_space(check, gen.name),
			[u for u in check if perms.can_view_space(u, gen.name)],
		)

	def test_large_community_preview_has_no_per_recipient_role_reads(self):
		comm = fx.create_community("Large audience", members=[self.member])
		for i in range(18):
			fx.create_space(f"Audience {i}", comm)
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
			patch("gameplan.permissions.get_audience_roles", wraps=perms.get_audience_roles) as rq,
		):
			t0 = perf_counter()
			impact = comm.get_visibility_change_impact(VISIBILITY_MEMBER_ACCESS)
		print(
			f"Visibility preview: {len(users)} users, 19 Spaces, {lookups} reads, {perf_counter() - t0:.3f}s"
		)
		self.assertEqual((lookups, rq.call_count, impact["users_losing_access"]), (0, 1, 32146))
		self.assertEqual(frappe.db.get_value("GP Team", comm.name, "visibility"), "General")
