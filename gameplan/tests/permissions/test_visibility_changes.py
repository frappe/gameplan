# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Tier changes require a Gameplan Admin, maintain is_anonymous_readable, and reconcile access state."""

from unittest.mock import patch

import frappe
from frappe.api.v2 import update_doc
from frappe.client import set_value

from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussions
from gameplan.gameplan.doctype.gp_team.gp_team import join_team
from gameplan.permissions import users_who_can_view_space
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase, local_values
from gameplan.visibility import (
	COMMUNITY_TIERS,
	SPACE_TIERS,
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
	find_anonymous_readable_drift,
	gameplan_users,
)

TRANSITIONS = {
	dt: [(b, a) for b in tiers for a in tiers if b != a]
	for dt, tiers in (("GP Team", COMMUNITY_TIERS), ("GP Project", SPACE_TIERS))
}
SPACE_STATE_DOCTYPES = ("GP Unread Record", "GP Pinned Project", "GP Followed Project")


def db_val(doc, field):
	return frappe.db.get_value(doc.doctype, doc.name, field)


def readable(space):
	return bool(db_val(space, "is_anonymous_readable"))


def add_space_state(user, space):
	user, team = getattr(user, "name", user), db_val(space, "team")
	prev = frappe.session.user
	frappe.set_user(user)
	try:
		for dt in SPACE_STATE_DOCTYPES:
			if not frappe.db.exists(dt, {"user": user, "project": str(space.name)}):
				vals = {
					"doctype": dt,
					"user": user,
					"project": space.name,
					**({} if dt == "GP Unread Record" else {"team": team}),
				}
				frappe.get_doc(vals).insert(ignore_permissions=True)
	finally:
		frappe.set_user(prev)


def space_state(user, space):
	user = getattr(user, "name", user)
	return {
		dt for dt in SPACE_STATE_DOCTYPES if frappe.db.exists(dt, {"user": user, "project": str(space.name)})
	}


class TestVisibilityChanges(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = fx.create_community(
			"Tier Guard Community", members=[self.member, self.second_member], admins=[self.second_member]
		)
		self.private_space = fx.create_space(
			"Tier Guard Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		self.general_space = fx.create_space("Tier Guard General Space", self.community)

	def test_unarchive_moves_merges_and_renames_require_admin_to_publish(self):
		public = fx.create_space("Public Destination", self.community, visibility=VISIBILITY_PUBLIC)
		disc = fx.create_discussion("Private Conversation", self.private_space, owner=self.member)
		for doc in (public, self.community):
			doc.archive()
			for enabled in (0, 1):
				for method in ("unarchive", "save"):
					with (
						patch.dict(frappe.conf, gameplan_public_access_enabled=enabled),
						self.as_user(self.second_member),
					):
						fresh = frappe.get_doc(doc.doctype, doc.name)
						with self.assertRaises(frappe.PermissionError):
							if method == "save":
								fresh.archived_at = fresh.archived_by = None
							getattr(fresh, method)()
						self.assertTrue(db_val(doc, "archived_at"))
			with self.as_user(self.admin):
				frappe.get_doc(doc.doctype, doc.name).unarchive()
			self.assertFalse(db_val(doc, "archived_at"))

		other_pub = fx.create_space("Already Public", self.community, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.member):
			post = frappe.get_doc(
				doctype="GP Discussion", project=public.name, title="Public Post", content="Hi"
			).insert()
			post.move_to_project(other_pub.name)
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("GP Discussion", disc.name).move_to_project(public.name)
			with self.assertRaises(frappe.PermissionError):
				set_value("GP Discussion", disc.name, "project", public.name)
			self.assertEqual(
				move_discussions([{"name": disc.name, "project": public.name}])["failure_count"], 1
			)
		self.assertEqual(
			(db_val(post, "project"), db_val(disc, "project")),
			(str(other_pub.name), str(self.private_space.name)),
		)

		pub_1 = fx.create_discussion("Public Conv 1", public, owner=self.member)
		pub_2 = fx.create_discussion("Public Conv 2", public, owner=self.member)
		for doc, field in (
			(fx.create_comment(disc, content="Private Comment", owner=self.member), "reference_name"),
			(fx.create_poll("Private Poll", disc, owner=self.member), "discussion"),
		):
			with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
				frappe.get_doc(doc.doctype, doc.name).update({field: pub_1.name}).save()
			self.assertEqual(db_val(doc, field), str(disc.name))
			self.save_as_admin(doc, **{field: pub_1.name})
			self.assertEqual(db_val(doc, field), str(pub_1.name))
		for doc, field in (
			(fx.create_comment(pub_1, content="Public Comment", owner=self.member), "reference_name"),
			(fx.create_poll("Public Poll", pub_1, owner=self.member), "discussion"),
		):
			with self.as_user(self.member):
				frappe.get_doc(doc.doctype, doc.name).update({field: pub_2.name}).save()
			self.assertEqual(db_val(doc, field), str(pub_2.name))
		task = fx.create_task("Public Space Task", space=public.name, owner=self.member)
		tc = frappe.get_doc(
			doctype="GP Comment", reference_doctype="GP Task", reference_name=task.name, content="Task"
		).insert()
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Comment", tc.name).update(
				{"reference_doctype": "GP Discussion", "reference_name": pub_1.name}
			).save()
		self.assertEqual(db_val(tc, "reference_doctype"), "GP Task")

		gen = fx.create_space("General History", self.community, visibility=VISIBILITY_GENERAL)
		gen_d = fx.create_discussion("General Conv", gen, owner=self.member)
		other_c = fx.create_community(
			"Other Community", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		c_priv, c_pub = (
			fx.create_comment(disc, owner=self.second_member),
			fx.create_comment(pub_1, owner=self.second_member),
		)
		p_priv, p_pub = (
			fx.create_poll("Gen Poll", disc, owner=self.second_member),
			fx.create_poll("Pub Poll", pub_1, owner=self.second_member),
		)
		for dt, name, target, msg in (
			("GP Project", gen.name, public.name, "Use Merge to combine Spaces."),
			("GP Discussion", disc.name, pub_1.name, "cannot be renamed or merged"),
			("GP Team", self.community.name, other_c.name, "Use Merge to combine Communities."),
			("GP Comment", c_priv.name, c_pub.name, "cannot be renamed or merged"),
			("GP Poll", p_priv.name, p_pub.name, "cannot be renamed or merged"),
		):
			with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError) as raised:
				frappe.get_doc(dt, name).rename(target, merge=True, force=True)
			self.assertIn(msg, str(raised.exception))
			self.assertTrue(frappe.db.exists(dt, name))
		self.assertEqual(db_val(gen_d, "project"), str(gen.name))
		self.assertEqual(db_val(disc, "project"), str(self.private_space.name))

		for sp in (self.private_space, gen):
			with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
				frappe.get_doc("GP Project", sp.name).merge_with_project(public.name)
		second_priv = fx.create_discussion("Second Private", self.private_space, owner=self.member)
		with self.as_user(self.admin):
			frappe.get_doc("GP Discussion", disc.name).move_to_project(public.name)
			frappe.get_doc("GP Project", self.private_space.name).merge_with_project(public.name)
			frappe.get_doc("GP Project", gen.name).merge_with_project(public.name)
			frappe.get_doc("GP Team", self.community.name).rename("publication-guard-renamed")
		for d in (disc, second_priv, gen_d):
			self.assertEqual(db_val(d, "project"), str(public.name))
		self.assertFalse(frappe.db.exists("GP Project", gen.name))
		self.assertTrue(frappe.db.exists("GP Team", "publication-guard-renamed"))

	def test_tier_guards_moves_transitions_and_anonymous_readable_drift(self):
		for user, doc, tier in (
			(self.member, self.private_space, VISIBILITY_GENERAL),
			(self.member, self.private_space, VISIBILITY_PUBLIC),
			(self.second_member, self.general_space, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.general_space, VISIBILITY_PUBLIC),
			(self.second_member, self.community, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.community, VISIBILITY_PUBLIC),
		):
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				frappe.get_doc(doc.doctype, doc.name).update({"visibility": tier}).save()
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				set_value(doc.doctype, doc.name, "visibility", tier)
			self.assertEqual(db_val(doc, "visibility"), doc.visibility)
		for user, doc in (
			(self.member, self.general_space),
			(self.second_member, self.general_space),
			(self.second_member, self.community),
			(self.guest, self.general_space),
		):
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				frappe.get_doc(doc.doctype, doc.name).set_visibility(VISIBILITY_MEMBER_ACCESS)
			self.assertEqual(db_val(doc, "visibility"), VISIBILITY_GENERAL)

		with self.as_user(self.member):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(
					doctype="GP Project",
					title="Born Public",
					team=self.community.name,
					visibility=VISIBILITY_PUBLIC,
				).insert()
			for vis in (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS):
				sp = frappe.get_doc(
					doctype="GP Project", title=f"Member {vis}", team=self.community.name, visibility=vis
				).insert()
				self.assertEqual(sp.visibility, vis)
			frappe.get_doc("GP Project", self.private_space.name).update({"title": "Renamed"}).save()
		self.assertEqual(db_val(self.private_space, "visibility"), VISIBILITY_MEMBER_ACCESS)

		closed = fx.create_community(
			"Closed Move Target", visibility=VISIBILITY_MEMBER_ACCESS, admins=[self.second_member]
		)
		other_open = fx.create_community(
			"Other Public", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		pub_sp = fx.create_space("Public Move", self.community, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.admin), self.assertRaises(frappe.ValidationError):
			frappe.get_doc("GP Project", pub_sp.name).move_to_team(closed.name)
		self.assertEqual((db_val(pub_sp, "team"), readable(pub_sp)), (self.community.name, True))
		with self.as_user(self.second_member):
			frappe.get_doc("GP Project", pub_sp.name).move_to_team(other_open.name)
		self.assertEqual(db_val(pub_sp, "team"), other_open.name)

		for dt in ("GP Team", "GP Project"):
			for before, after in TRANSITIONS[dt]:
				doc = (
					fx.create_community(f"Admin {before} to {after}", visibility=before)
					if dt == "GP Team"
					else fx.create_space(f"Admin {before} to {after}", self.community, visibility=before)
				)
				with self.as_user(self.admin):
					doc = frappe.get_doc(dt, doc.name)
					doc.set_visibility(after)
				self.assertEqual((db_val(doc, "visibility"), doc.visibility_set_by), (after, self.admin.name))
		with self.as_user(self.admin), self.assertRaises(frappe.ValidationError):
			frappe.get_doc("GP Project", self.general_space.name).set_visibility("Open")

		# is_anonymous_readable placement, spoofing, uncategorized, archives, and drift.
		for (c_t, s_t), sp in fx.create_visibility_matrix("Rule").items():
			self.assertEqual(readable(sp), c_t == VISIBILITY_GENERAL and s_t == VISIBILITY_PUBLIC)
		with self.assertRaises(frappe.ValidationError):
			fx.create_space("Rule Closed Public", closed, visibility=VISIBILITY_PUBLIC)
		frappe.db.set_value("GP Project", self.general_space.name, "is_anonymous_readable", 1)
		self.save_as_admin(self.general_space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(self.general_space))
		uncat = frappe.get_doc(doctype="GP Project", title="Rule Uncat", visibility=VISIBILITY_PUBLIC).insert(
			ignore_permissions=True
		)
		self.assertEqual((uncat.team, readable(uncat)), (None, False))
		with self.as_user(self.member), local_values(form_dict=frappe._dict(is_anonymous_readable=1)):
			update_doc("GP Project", str(self.private_space.name))
		self.assertFalse(readable(self.private_space))

		comm = fx.create_community("Follow Community", visibility=VISIBILITY_GENERAL)
		space, sibling = (
			fx.create_space("Follow Space", comm, visibility=VISIBILITY_PUBLIC),
			fx.create_space("Follow Sibling", comm, visibility=VISIBILITY_PUBLIC),
		)
		with self.assertRaises(frappe.ValidationError):
			self.save_as_admin(comm, visibility=VISIBILITY_MEMBER_ACCESS)
		self.run_as_admin(space, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, True))
		self.run_as_admin(space, "unarchive")
		self.run_as_admin(comm, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, False))
		self.run_as_admin(comm, "unarchive")
		self.assertEqual((readable(space), readable(sibling)), (True, True))
		for step, doc, args in (
			(self.run_as_admin, space, ("move_to_team", other_open.name)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_MEMBER_ACCESS}),
			(self.run_as_admin, comm, ("archive",)),
			(self.run_as_admin, sibling, ("move_to_team", other_open.name)),
			(self.save_as_admin, sibling, {"visibility": VISIBILITY_GENERAL}),
			(self.run_as_admin, comm, ("unarchive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_PUBLIC}),
			(self.run_as_admin, sibling, ("archive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_GENERAL}),
		):
			step(doc, **args) if isinstance(args, dict) else step(doc, *args)
			self.assertEqual(find_anonymous_readable_drift(), [])
		self.save_as_admin(comm, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(space))

	def test_reconciliation_guest_grants_and_impact_preview(self):
		space = fx.create_space("Impact Space", self.community, members=[self.member])
		for i in range(3):
			fx.create_discussion(f"Impact Discussion {i}", space, owner=self.member)
		for u in (self.member, self.second_member):
			add_space_state(u, space)

		# Impact preview gates, rollbacks, counts, blockers, and archived demotion.
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Project", space.name).get_visibility_change_impact(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			self.visibility_impact(space, "Open")
		pub = self.visibility_impact(space, VISIBILITY_PUBLIC)
		self.assertEqual(
			(pub["discussions_made_public"], pub["discussions_no_longer_public"], readable(space)),
			(3, 0, False),
		)
		tighten = self.visibility_impact(space, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(db_val(space, "visibility"), VISIBILITY_GENERAL)
		self.assertEqual(
			tuple(
				tighten[k]
				for k in (
					"users_losing_access",
					"users_gaining_access",
					"spaces_losing_readers",
					"discussions_revealed",
					"losing_access_are_guests",
					"leaving_public",
				)
			),
			(2, 0, 1, 0, False, False),
		)
		self.assertEqual(
			set(tighten["users_losing_access_names"]), {self.second_member.full_name, self.outsider.full_name}
		)
		comm_imp = self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(
			(comm_imp["readers_after"], comm_imp["users_losing_access"], comm_imp["spaces_losing_readers"]),
			(None, 1, 3),
		)

		# Tightening reconciles lost readers' state; loosening preserves state and counts revealed posts.
		self.save_as_admin(space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(
			(space_state(self.second_member, space), space_state(self.member, space)),
			(set(), set(SPACE_STATE_DOCTYPES)),
		)
		actual = set(users_who_can_view_space(gameplan_users(), space.name))
		self.assertTrue(self.member.name in actual and tighten["readers_after"] == len(actual))
		loosen = self.visibility_impact(space, VISIBILITY_GENERAL)
		self.assertEqual(
			(loosen["users_gaining_access"], loosen["users_losing_access"], loosen["discussions_revealed"]),
			(2, 0, 3),
		)

		add_space_state(self.second_member, space)
		before = {u: space_state(u, space) for u in (self.member, self.second_member)}
		self.save_as_admin(space, visibility=VISIBILITY_GENERAL)
		for u, state in before.items():
			self.assertEqual(space_state(u, space), state)

		self.save_as_admin(space, visibility=VISIBILITY_PUBLIC)
		unpub = self.visibility_impact(space, VISIBILITY_GENERAL)
		self.assertEqual(
			(unpub["discussions_no_longer_public"], unpub["leaving_public"], readable(space)), (3, True, True)
		)
		archived = fx.create_space("Impact Old Public", self.community, visibility=VISIBILITY_PUBLIC)
		frappe.db.set_value("GP Project", archived.name, "archived_at", frappe.utils.now())
		self.assertEqual(
			self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)["blocked_by"], ["Impact Space"]
		)
		self.assertEqual(self.visibility_impact(self.community, VISIBILITY_GENERAL)["blocked_by"], [])

		fx.create_community("Reconcile Outsider Community", members=[self.outsider])
		self.save_as_admin(space, visibility=VISIBILITY_GENERAL)
		add_space_state(self.outsider, space)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(
			(db_val(self.community, "visibility"), db_val(archived, "visibility")),
			(VISIBILITY_MEMBER_ACCESS, VISIBILITY_GENERAL),
		)
		self.assertEqual(
			(space_state(self.outsider, space), space_state(self.second_member, space)),
			(set(), set(SPACE_STATE_DOCTYPES)),
		)
		self.assertEqual(self.visibility_impact(space, VISIBILITY_PUBLIC)["discussions_made_public"], 0)
		with self.as_user(self.outsider), self.assertRaises(frappe.PermissionError):
			join_team(self.community.name)

		self.save_as_admin(self.community, visibility=VISIBILITY_GENERAL)
		fx.grant_guest_access(self.guest, space)
		for b, a in TRANSITIONS["GP Project"]:
			self.save_as_admin(space, visibility=b)
			self.save_as_admin(space, visibility=a)
			self.assertTrue(
				frappe.db.exists("GP Guest Access", {"user": self.guest.name, "project": space.name})
			)
