# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Tier changes require a Gameplan Admin, maintain is_anonymous_readable, and reconcile access state."""

from unittest.mock import patch

import frappe
from frappe.api.v2 import update_doc
from frappe.client import set_value

from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussions
from gameplan.gameplan.doctype.gp_team.gp_team import join_team
from gameplan.tests.base import GameplanTestCase, local_values
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	create_task,
	create_visibility_matrix,
	grant_guest_access,
)
from gameplan.visibility import (
	COMMUNITY_TIERS,
	SPACE_TIERS,
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
	find_anonymous_readable_drift,
)

TRANSITIONS = {
	doctype: [(before, after) for before in tiers for after in tiers if before != after]
	for doctype, tiers in (("GP Team", COMMUNITY_TIERS), ("GP Project", SPACE_TIERS))
}
SPACE_STATE_DOCTYPES = ("GP Unread Record", "GP Pinned Project", "GP Followed Project")


def stored_visibility(doc):
	return frappe.db.get_value(doc.doctype, doc.name, "visibility")


def readable(space):
	return bool(frappe.db.get_value("GP Project", space.name, "is_anonymous_readable"))


def add_space_state(user, space):
	user, team = getattr(user, "name", user), frappe.db.get_value("GP Project", space.name, "team")
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		for doctype in SPACE_STATE_DOCTYPES:
			if not frappe.db.exists(doctype, {"user": user, "project": str(space.name)}):
				values = {"doctype": doctype, "user": user, "project": space.name}
				if doctype != "GP Unread Record":
					values["team"] = team
				frappe.get_doc(values).insert(ignore_permissions=True)
	finally:
		frappe.set_user(previous)


def space_state(user, space):
	user = getattr(user, "name", user)
	return {
		dt for dt in SPACE_STATE_DOCTYPES if frappe.db.exists(dt, {"user": user, "project": str(space.name)})
	}


class TestPublicationTransitions(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community(
			"Publication Guard", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		self.public = create_space("Public Destination", self.community, visibility=VISIBILITY_PUBLIC)
		self.private = create_space(
			"Private History",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		self.discussion = create_discussion("Private Conversation", self.private, owner=self.member)

	def test_unarchive_moves_merges_and_renames_require_admin_to_publish(self):
		for doc in (self.public, self.community):
			doc.archive()
			for enabled in (0, 1):
				for method in ("unarchive", "save"):
					with (
						self.subTest(doctype=doc.doctype, enabled=enabled, method=method),
						patch.dict(frappe.conf, gameplan_public_access_enabled=enabled),
						self.as_user(self.second_member),
					):
						fresh = frappe.get_doc(doc.doctype, doc.name)
						with self.assertRaises(frappe.PermissionError):
							if method == "save":
								fresh.archived_at = fresh.archived_by = None
							getattr(fresh, method)()
						self.assertTrue(frappe.db.get_value(doc.doctype, doc.name, "archived_at"))
			with self.as_user(self.admin):
				frappe.get_doc(doc.doctype, doc.name).unarchive()
			self.assertFalse(frappe.db.get_value(doc.doctype, doc.name, "archived_at"))

		# Moving/merging into Public requires admin; Public-to-Public stays open.
		other_public = create_space("Already Public", self.community, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.member):
			post = frappe.get_doc(
				doctype="GP Discussion", project=self.public.name, title="Public Post", content="Hello"
			).insert()
			post.move_to_project(other_public.name)
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("GP Discussion", self.discussion.name).move_to_project(self.public.name)
			with self.assertRaises(frappe.PermissionError):
				set_value("GP Discussion", self.discussion.name, "project", self.public.name)
			self.assertEqual(
				move_discussions([{"name": self.discussion.name, "project": self.public.name}])[
					"failure_count"
				],
				1,
			)
		self.assertEqual(frappe.db.get_value("GP Discussion", post.name, "project"), str(other_public.name))
		self.assertEqual(
			frappe.db.get_value("GP Discussion", self.discussion.name, "project"), str(self.private.name)
		)

		# Publishing private or task comments/polls requires admin; public-to-public stays open.
		pub_1 = create_discussion("Public Conv 1", self.public, owner=self.member)
		pub_2 = create_discussion("Public Conv 2", self.public, owner=self.member)
		for doc, field in (
			(create_comment(self.discussion, content="Private Comment", owner=self.member), "reference_name"),
			(create_poll("Private Poll", self.discussion, owner=self.member), "discussion"),
		):
			with self.subTest(publish_child=doc.doctype):
				with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
					fresh = frappe.get_doc(doc.doctype, doc.name)
					fresh.set(field, pub_1.name)
					fresh.save()
				self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, field), str(self.discussion.name))
				self.save_as_admin(doc, **{field: pub_1.name})
				self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, field), str(pub_1.name))
		for doc, field in (
			(create_comment(pub_1, content="Public Comment", owner=self.member), "reference_name"),
			(create_poll("Public Poll", pub_1, owner=self.member), "discussion"),
		):
			with self.as_user(self.member):
				fresh = frappe.get_doc(doc.doctype, doc.name)
				fresh.set(field, pub_2.name)
				fresh.save()
			self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, field), str(pub_2.name))
		task = create_task("Public Space Task", space=self.public.name, owner=self.member)
		task_comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=task.name,
			content="Task Comment",
		).insert()
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			fresh = frappe.get_doc("GP Comment", task_comment.name)
			fresh.reference_doctype, fresh.reference_name = "GP Discussion", pub_1.name
			fresh.save()
		self.assertEqual(frappe.db.get_value("GP Comment", task_comment.name, "reference_doctype"), "GP Task")

		# Inherited rename cannot merge records; community rename stays allowed for admin.
		general = create_space("General History", self.community, visibility=VISIBILITY_GENERAL)
		gen_disc = create_discussion("General Conversation", general, owner=self.member)
		other_comm = create_community(
			"Other Community", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		c_priv, c_pub = (
			create_comment(self.discussion, owner=self.second_member),
			create_comment(pub_1, owner=self.second_member),
		)
		p_priv, p_pub = (
			create_poll("Gen Poll", self.discussion, owner=self.second_member),
			create_poll("Pub Poll", pub_1, owner=self.second_member),
		)
		for doctype, name, target, msg in (
			("GP Project", general.name, self.public.name, "Use Merge to combine Spaces."),
			("GP Discussion", self.discussion.name, pub_1.name, "cannot be renamed or merged"),
			("GP Team", self.community.name, other_comm.name, "Use Merge to combine Communities."),
			("GP Comment", c_priv.name, c_pub.name, "cannot be renamed or merged"),
			("GP Poll", p_priv.name, p_pub.name, "cannot be renamed or merged"),
		):
			with self.subTest(rename=doctype):
				with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError) as raised:
					frappe.get_doc(doctype, name).rename(target, merge=True, force=True)
				self.assertIn(msg, str(raised.exception))
				self.assertTrue(frappe.db.exists(doctype, name))

		# Non-admin merges into Public are refused; admin moves, merges, and renames succeed.
		for space in (self.private, general):
			with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
				frappe.get_doc("GP Project", space.name).merge_with_project(self.public.name)
		second_priv = create_discussion("Second Private", self.private, owner=self.member)
		with self.as_user(self.admin):
			frappe.get_doc("GP Discussion", self.discussion.name).move_to_project(self.public.name)
			frappe.get_doc("GP Project", self.private.name).merge_with_project(self.public.name)
			frappe.get_doc("GP Project", general.name).merge_with_project(self.public.name)
			frappe.get_doc("GP Team", self.community.name).rename("publication-guard-renamed")
		for disc in (self.discussion, second_priv, gen_disc):
			self.assertEqual(
				frappe.db.get_value("GP Discussion", disc.name, "project"), str(self.public.name)
			)
		self.assertFalse(frappe.db.exists("GP Project", general.name))
		self.assertTrue(frappe.db.exists("GP Team", "publication-guard-renamed"))


class TestTierGuardsReadableFlagsAndImpact(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community(
			"Tier Guard Community", members=[self.member, self.second_member], admins=[self.second_member]
		)
		self.private_space = create_space(
			"Tier Guard Private Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.general_space = create_space("Tier Guard General Space", self.community)

	def test_non_admins_cannot_change_tiers_while_admins_transition_and_move_safely(self):
		for user, doc, tier in (
			(self.member, self.private_space, VISIBILITY_GENERAL),
			(self.member, self.private_space, VISIBILITY_PUBLIC),
			(self.second_member, self.general_space, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.general_space, VISIBILITY_PUBLIC),
			(self.second_member, self.community, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.community, VISIBILITY_PUBLIC),
		):
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				fresh = frappe.get_doc(doc.doctype, doc.name)
				fresh.visibility = tier
				fresh.save()
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				set_value(doc.doctype, doc.name, "visibility", tier)
			self.assertEqual(stored_visibility(doc), doc.visibility)
		for user, doc in (
			(self.member, self.general_space),
			(self.second_member, self.general_space),
			(self.second_member, self.community),
			(self.guest, self.general_space),
		):
			with self.as_user(user), self.assertRaises(frappe.PermissionError):
				frappe.get_doc(doc.doctype, doc.name).set_visibility(VISIBILITY_MEMBER_ACCESS)
			self.assertEqual(stored_visibility(doc), VISIBILITY_GENERAL)

		with self.as_user(self.member):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(
					doctype="GP Project",
					title="Born Public",
					team=self.community.name,
					visibility=VISIBILITY_PUBLIC,
				).insert()
			for visibility in (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS):
				space = frappe.get_doc(
					doctype="GP Project",
					title=f"Member Made {visibility}",
					team=self.community.name,
					visibility=visibility,
				).insert()
				self.assertEqual(space.visibility, visibility)
			space = frappe.get_doc("GP Project", self.private_space.name)
			space.title = "Renamed By A Member"
			space.save()
		self.assertEqual(stored_visibility(self.private_space), VISIBILITY_MEMBER_ACCESS)

		closed = create_community(
			"Closed Move Target", visibility=VISIBILITY_MEMBER_ACCESS, admins=[self.second_member]
		)
		other_open = create_community(
			"Other Public Community", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		pub_space = create_space("Public Move Space", self.community, visibility=VISIBILITY_PUBLIC)
		with self.as_user(self.admin), self.assertRaises(frappe.ValidationError):
			frappe.get_doc("GP Project", pub_space.name).move_to_team(closed.name)
		self.assertEqual(frappe.db.get_value("GP Project", pub_space.name, "team"), self.community.name)
		self.assertTrue(readable(pub_space))
		with self.as_user(self.second_member):
			frappe.get_doc("GP Project", pub_space.name).move_to_team(other_open.name)
		self.assertEqual(frappe.db.get_value("GP Project", pub_space.name, "team"), other_open.name)

		for doctype in ("GP Team", "GP Project"):
			for before, after in TRANSITIONS[doctype]:
				with self.subTest(doctype=doctype, before=before, after=after):
					doc = (
						create_community(f"Admin {before} to {after}", visibility=before)
						if doctype == "GP Team"
						else create_space(f"Admin {before} to {after}", self.community, visibility=before)
					)
					with self.as_user(self.admin):
						doc = frappe.get_doc(doctype, doc.name)
						doc.set_visibility(after)
					self.assertEqual(
						(stored_visibility(doc), doc.visibility_set_by), (after, self.admin.name)
					)
		with self.as_user(self.admin), self.assertRaises(frappe.ValidationError):
			frappe.get_doc("GP Project", self.general_space.name).set_visibility("Open")

	def test_anonymous_readable_flag_placement_spoofing_archives_and_drift(self):
		for (c_tier, s_tier), space in create_visibility_matrix("Rule").items():
			self.assertEqual(readable(space), c_tier == VISIBILITY_GENERAL and s_tier == VISIBILITY_PUBLIC)

		closed = create_community("Rule Closed", visibility=VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			create_space("Rule Closed Public", closed, visibility=VISIBILITY_PUBLIC)

		frappe.db.set_value("GP Project", self.general_space.name, "is_anonymous_readable", 1)
		self.save_as_admin(self.general_space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(self.general_space))

		uncat = frappe.get_doc(
			doctype="GP Project", title="Rule Uncategorized", visibility=VISIBILITY_PUBLIC
		).insert(ignore_permissions=True)
		self.assertEqual((uncat.team, readable(uncat)), (None, False))

		with self.as_user(self.member), local_values(form_dict=frappe._dict(is_anonymous_readable=1)):
			update_doc("GP Project", str(self.private_space.name))
		self.assertFalse(readable(self.private_space))

		comm = create_community("Follow Community", visibility=VISIBILITY_GENERAL)
		space = create_space("Follow Space", comm, visibility=VISIBILITY_PUBLIC)
		sibling = create_space("Follow Sibling", comm, visibility=VISIBILITY_PUBLIC)
		self.assertTrue(readable(space))
		with self.assertRaises(frappe.ValidationError):
			self.save_as_admin(comm, visibility=VISIBILITY_MEMBER_ACCESS)
		self.run_as_admin(space, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, True))
		self.run_as_admin(space, "unarchive")
		self.run_as_admin(comm, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, False))
		self.run_as_admin(comm, "unarchive")
		self.assertEqual((readable(space), readable(sibling)), (True, True))

		other = create_community("Follow Other", visibility=VISIBILITY_GENERAL)
		for step, doc, args in (
			(self.run_as_admin, space, ("move_to_team", other.name)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_MEMBER_ACCESS}),
			(self.run_as_admin, comm, ("archive",)),
			(self.run_as_admin, sibling, ("move_to_team", other.name)),
			(self.save_as_admin, sibling, {"visibility": VISIBILITY_GENERAL}),
			(self.run_as_admin, comm, ("unarchive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_PUBLIC}),
			(self.run_as_admin, sibling, ("archive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_GENERAL}),
		):
			step(doc, **args) if isinstance(args, dict) else step(doc, *args)
			self.assertEqual(find_anonymous_readable_drift(), [], f"after {step.__name__}{args}")
		self.save_as_admin(comm, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(space))

	def test_access_state_reconciliation_and_guest_grants_survive_transitions(self):
		space = create_space("Reconcile Space", self.community, members=[self.member])
		create_discussion("Reconcile Discussion", space, owner=self.member)
		for user in (self.member, self.second_member):
			add_space_state(user, space)
		self.save_as_admin(space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(space_state(self.second_member, space), set())
		self.assertEqual(space_state(self.member, space), set(SPACE_STATE_DOCTYPES))

		add_space_state(self.second_member, space)
		before = {u: space_state(u, space) for u in (self.member, self.second_member)}
		self.save_as_admin(space, visibility=VISIBILITY_GENERAL)
		for u, state in before.items():
			self.assertEqual(space_state(u, space), state)

		create_community("Reconcile Outsider Community", members=[self.outsider])
		add_space_state(self.outsider, space)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(space_state(self.outsider, space), set())
		self.assertEqual(space_state(self.second_member, space), set(SPACE_STATE_DOCTYPES))
		with self.as_user(self.outsider), self.assertRaises(frappe.PermissionError):
			join_team(self.community.name)

		self.save_as_admin(self.community, visibility=VISIBILITY_GENERAL)
		grant_guest_access(self.guest, space)
		for b, a in TRANSITIONS["GP Project"]:
			with self.subTest(before=b, after=a):
				self.save_as_admin(space, visibility=b)
				self.save_as_admin(space, visibility=a)
				self.assertTrue(
					frappe.db.exists("GP Guest Access", {"user": self.guest.name, "project": space.name})
				)

	def test_impact_preview_counts_rollbacks_blockers_and_archived_demotion(self):
		from gameplan.permissions import users_who_can_view_space
		from gameplan.visibility import gameplan_users

		space = create_space("Impact Space", self.community, members=[self.member])
		for i in range(3):
			create_discussion(f"Impact Discussion {i}", space, owner=self.member)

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
		self.assertEqual(stored_visibility(space), VISIBILITY_GENERAL)
		self.assertEqual(
			(
				tighten["users_losing_access"],
				tighten["users_gaining_access"],
				tighten["spaces_losing_readers"],
				tighten["discussions_revealed"],
				tighten["losing_access_are_guests"],
				tighten["leaving_public"],
			),
			(2, 0, 1, 0, False, False),
		)
		self.assertEqual(
			set(tighten["users_losing_access_names"]), {self.second_member.full_name, self.outsider.full_name}
		)

		self.assertIsNone(self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)["readers_after"])
		comm_impact = self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual((comm_impact["users_losing_access"], comm_impact["spaces_losing_readers"]), (1, 3))

		self.save_as_admin(space, visibility=VISIBILITY_MEMBER_ACCESS)
		actual_readers = set(users_who_can_view_space(gameplan_users(), space.name))
		self.assertIn(self.member.name, actual_readers)
		self.assertEqual(tighten["readers_after"], len(actual_readers))

		loosen = self.visibility_impact(space, VISIBILITY_GENERAL)
		self.assertEqual(
			(loosen["users_gaining_access"], loosen["users_losing_access"], loosen["discussions_revealed"]),
			(2, 0, 3),
		)

		self.save_as_admin(space, visibility=VISIBILITY_PUBLIC)
		unpub = self.visibility_impact(space, VISIBILITY_GENERAL)
		self.assertEqual(
			(unpub["discussions_no_longer_public"], unpub["leaving_public"], readable(space)), (3, True, True)
		)

		# Active Public spaces block closing; archived ones demote; closed host yields 0 made public.
		archived = create_space("Impact Old Public", self.community, visibility=VISIBILITY_PUBLIC)
		frappe.db.set_value("GP Project", archived.name, "archived_at", frappe.utils.now())
		self.assertEqual(
			self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)["blocked_by"], ["Impact Space"]
		)
		self.assertEqual(self.visibility_impact(self.community, VISIBILITY_GENERAL)["blocked_by"], [])
		self.save_as_admin(space, visibility=VISIBILITY_GENERAL)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(
			(stored_visibility(self.community), stored_visibility(archived)),
			(VISIBILITY_MEMBER_ACCESS, VISIBILITY_GENERAL),
		)
		self.assertEqual(self.visibility_impact(space, VISIBILITY_PUBLIC)["discussions_made_public"], 0)
