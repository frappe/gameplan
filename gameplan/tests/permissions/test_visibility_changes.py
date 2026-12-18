# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Tier changes require a Gameplan Admin and reconcile unread records, pins, and follows."""

from unittest.mock import patch

import frappe
from frappe.client import set_value

from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussions
from gameplan.gameplan.doctype.gp_team.gp_team import join_team
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	create_task,
	grant_guest_access,
)
from gameplan.visibility import (
	COMMUNITY_TIERS,
	SPACE_TIERS,
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
)

TRANSITIONS = {
	doctype: [(before, after) for before in tiers for after in tiers if before != after]
	for doctype, tiers in (("GP Team", COMMUNITY_TIERS), ("GP Project", SPACE_TIERS))
}
SPACE_STATE_DOCTYPES = ("GP Unread Record", "GP Pinned Project", "GP Followed Project")


def stored_visibility(doc):
	return frappe.db.get_value(doc.doctype, doc.name, "visibility")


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

	def test_unarchive_requires_admin_on_both_methods_and_plain_saves_even_when_switch_is_off(self):
		for doc in (self.public, self.community):
			doc.archive()
			for enabled in (0, 1):
				for method in ("unarchive", "save"):
					with self.subTest(doctype=doc.doctype, enabled=enabled, method=method):
						with (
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

	def test_publishing_discussions_or_merging_private_spaces_requires_admin_while_public_moves_stay_open(
		self,
	):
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
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Project", self.private.name).merge_with_project(self.public.name)
		self.assertTrue(frappe.db.exists("GP Project", self.private.name))
		with self.as_user(self.admin):
			frappe.get_doc("GP Discussion", self.discussion.name).move_to_project(self.public.name)
		self.assertEqual(
			frappe.db.get_value("GP Discussion", self.discussion.name, "project"), str(self.public.name)
		)
		# Move a second private discussion by merging the private space as admin.
		second_private = create_discussion("Second Private", self.private, owner=self.member)
		with self.as_user(self.admin):
			frappe.get_doc("GP Project", self.private.name).merge_with_project(self.public.name)
		self.assertEqual(
			frappe.db.get_value("GP Discussion", second_private.name, "project"), str(self.public.name)
		)

	def test_inherited_rename_route_cannot_merge_gameplan_records_while_community_rename_stays(self):
		general = create_space("General History", self.community, visibility=VISIBILITY_GENERAL)
		general_discussion = create_discussion("General Conversation", general, owner=self.member)
		other_community = create_community(
			"Other Community", visibility=VISIBILITY_GENERAL, admins=[self.second_member]
		)
		public_discussion = create_discussion("Public Conversation", self.public, owner=self.member)
		comment = create_comment(self.discussion, owner=self.second_member)
		public_comment = create_comment(public_discussion, owner=self.second_member)
		poll = create_poll("General Poll", self.discussion, owner=self.second_member)
		public_poll = create_poll("Public Poll", public_discussion, owner=self.second_member)
		for doctype, name, target, message in (
			("GP Project", general.name, self.public.name, "Use Merge to combine Spaces."),
			("GP Discussion", self.discussion.name, public_discussion.name, "cannot be renamed or merged"),
			("GP Team", self.community.name, other_community.name, "Use Merge to combine Communities."),
			("GP Comment", comment.name, public_comment.name, "cannot be renamed or merged"),
			("GP Poll", poll.name, public_poll.name, "cannot be renamed or merged"),
		):
			with self.subTest(doctype=doctype):
				with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError) as raised:
					frappe.get_doc(doctype, name).rename(target, merge=True, force=True)
				self.assertIn(message, str(raised.exception))
				self.assertTrue(frappe.db.exists(doctype, name))
		self.assertEqual(
			frappe.db.get_value("GP Discussion", general_discussion.name, "project"), str(general.name)
		)
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Project", general.name).merge_with_project(self.public.name)
		with self.as_user(self.admin):
			frappe.get_doc("GP Project", general.name).merge_with_project(self.public.name)
			frappe.get_doc("GP Team", self.community.name).rename("publication-guard-renamed")
		self.assertFalse(frappe.db.exists("GP Project", general.name))
		self.assertEqual(
			frappe.db.get_value("GP Discussion", general_discussion.name, "project"), str(self.public.name)
		)
		self.assertTrue(frappe.db.exists("GP Team", "publication-guard-renamed"))

	def test_publishing_private_or_task_replies_requires_admin_while_public_to_public_stays_open(self):
		public_1 = create_discussion("Public Conversation 1", self.public, owner=self.member)
		public_2 = create_discussion("Public Conversation 2", self.public, owner=self.member)
		for doc, field in (
			(create_comment(self.discussion, content="Private Comment", owner=self.member), "reference_name"),
			(create_poll("Private Poll", self.discussion, owner=self.member), "discussion"),
		):
			with self.subTest(doctype=doc.doctype):
				with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
					fresh = frappe.get_doc(doc.doctype, doc.name)
					fresh.set(field, public_1.name)
					fresh.save()
				self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, field), str(self.discussion.name))
				self.save_as_admin(doc, **{field: public_1.name})
				self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, field), str(public_1.name))
		# Moving between already-public discussions stays allowed for members.
		pub_comment = create_comment(public_1, content="Public Comment", owner=self.member)
		pub_poll = create_poll("Public Poll", public_1, owner=self.member)
		with self.as_user(self.member):
			c = frappe.get_doc("GP Comment", pub_comment.name)
			c.reference_name = public_2.name
			c.save()
			p = frappe.get_doc("GP Poll", pub_poll.name)
			p.discussion = public_2.name
			p.save()
		self.assertEqual(
			frappe.db.get_value("GP Comment", pub_comment.name, "reference_name"), str(public_2.name)
		)
		self.assertEqual(frappe.db.get_value("GP Poll", pub_poll.name, "discussion"), str(public_2.name))
		# Task comments cannot be published without admin either.
		task = create_task("Public Space Task", space=self.public.name, owner=self.member)
		task_comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=task.name,
			content="Task Comment",
		).insert()
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			fresh = frappe.get_doc("GP Comment", task_comment.name)
			fresh.reference_doctype, fresh.reference_name = "GP Discussion", public_1.name
			fresh.save()
		self.assertEqual(frappe.db.get_value("GP Comment", task_comment.name, "reference_doctype"), "GP Task")


class TestWhoMayChangeATier(GameplanTestCase):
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

	def assert_change_refused(self, user, doc, visibility):
		with self.as_user(user), self.assertRaises(frappe.PermissionError):
			fresh = frappe.get_doc(doc.doctype, doc.name)
			fresh.visibility = visibility
			fresh.save()
		with self.as_user(user), self.assertRaises(frappe.PermissionError):
			set_value(doc.doctype, doc.name, "visibility", visibility)
		self.assertEqual(stored_visibility(doc), doc.visibility)

	def test_non_admins_cannot_change_tiers_or_create_public_spaces_but_keep_other_saves(self):
		for user, doc, tier in (
			(self.member, self.private_space, VISIBILITY_GENERAL),
			(self.member, self.private_space, VISIBILITY_PUBLIC),
			(self.second_member, self.general_space, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.general_space, VISIBILITY_PUBLIC),
			(self.second_member, self.community, VISIBILITY_MEMBER_ACCESS),
			(self.second_member, self.community, VISIBILITY_PUBLIC),
		):
			self.assert_change_refused(user, doc, tier)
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
					title="Born Public Space",
					team=self.community.name,
					visibility=VISIBILITY_PUBLIC,
				).insert()
			for visibility in (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS):
				space = frappe.get_doc(
					doctype="GP Project",
					title=f"Member Made {visibility} Space",
					team=self.community.name,
					visibility=visibility,
				).insert()
				self.assertEqual(space.visibility, visibility)
			space = frappe.get_doc("GP Project", self.private_space.name)
			space.title = "Renamed By A Member"
			space.save()
		self.assertEqual(stored_visibility(self.private_space), VISIBILITY_MEMBER_ACCESS)

	def test_public_space_moves_and_admin_tier_transitions_and_set_visibility(self):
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
		self.assertTrue(frappe.db.get_value("GP Project", pub_space.name, "is_anonymous_readable"))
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
					self.assertEqual(stored_visibility(doc), after)
					self.assertEqual(doc.visibility_set_by, self.admin.name)
		with self.as_user(self.admin), self.assertRaises(frappe.ValidationError):
			frappe.get_doc("GP Project", self.general_space.name).set_visibility("Open")


class TestAccessStateFollowsATierChange(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Reconcile Community", members=[self.member, self.second_member])
		self.space = create_space("Reconcile Space", self.community, members=[self.member])
		self.discussion = create_discussion("Reconcile Discussion", self.space, owner=self.member)
		for user in (self.member, self.second_member):
			add_space_state(user, self.space)

	def test_tightening_drops_state_for_lost_readers_only_and_loosening_keeps_state(self):
		self.save_as_admin(self.space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(space_state(self.second_member, self.space), set())
		self.assertEqual(space_state(self.member, self.space), set(SPACE_STATE_DOCTYPES))

		add_space_state(self.second_member, self.space)
		before = {user: space_state(user, self.space) for user in (self.member, self.second_member)}
		self.save_as_admin(self.space, visibility=VISIBILITY_GENERAL)
		for user, state in before.items():
			self.assertEqual(space_state(user, self.space), state, user)

		create_community("Reconcile Outsider Community", members=[self.outsider])
		add_space_state(self.outsider, self.space)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(space_state(self.outsider, self.space), set())
		self.assertEqual(space_state(self.second_member, self.space), set(SPACE_STATE_DOCTYPES))
		with self.as_user(self.outsider), self.assertRaises(frappe.PermissionError):
			join_team(self.community.name)

	def test_guest_access_survives_every_transition(self):
		grant_guest_access(self.guest, self.space)
		for before, after in TRANSITIONS["GP Project"]:
			with self.subTest(before=before, after=after):
				self.save_as_admin(self.space, visibility=before)
				self.save_as_admin(self.space, visibility=after)
				self.assertTrue(
					frappe.db.exists("GP Guest Access", {"user": self.guest.name, "project": self.space.name})
				)


class TestVisibilityChangeImpact(GameplanTestCase):
	"""The counts the confirmation dialog shows before a tier changes."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Impact Community", members=[self.member, self.second_member])
		self.space = create_space("Impact Space", self.community, members=[self.member])
		for index in range(3):
			create_discussion(f"Impact Discussion {index}", self.space, owner=self.member)

	def test_impact_preview_gates_rolls_back_and_counts_access_and_public_transitions(self):
		from gameplan.mixins.visibility import gameplan_users
		from gameplan.permissions import users_who_can_view_space

		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Project", self.space.name).get_visibility_change_impact(
				VISIBILITY_MEMBER_ACCESS
			)
		with self.assertRaises(frappe.ValidationError):
			self.visibility_impact(self.space, "Open")

		tighten = self.visibility_impact(self.space, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(stored_visibility(self.space), VISIBILITY_GENERAL)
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

		# Community impact omits readers_after and counts only General spaces losing readers.
		self.assertIsNone(self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)["readers_after"])
		create_space("Impact Private Space", self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		comm_impact = self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual((comm_impact["users_losing_access"], comm_impact["spaces_losing_readers"]), (1, 2))

		# Tightening then loosening verifies readers_after and discussions_revealed.
		self.save_as_admin(self.space, visibility=VISIBILITY_MEMBER_ACCESS)
		actual_readers = set(users_who_can_view_space(gameplan_users(), self.space.name))
		self.assertIn(self.member.name, actual_readers)
		self.assertEqual(tighten["readers_after"], len(actual_readers))

		loosen = self.visibility_impact(self.space, VISIBILITY_GENERAL)
		self.assertEqual(
			(loosen["users_gaining_access"], loosen["users_losing_access"], loosen["discussions_revealed"]),
			(2, 0, 3),
		)

		self.save_as_admin(self.space, visibility=VISIBILITY_PUBLIC)
		self.assertTrue(self.visibility_impact(self.space, VISIBILITY_GENERAL)["leaving_public"])

	def test_closing_community_reports_active_public_blockers_and_demotes_archived_public_spaces(self):
		active_pub = create_space("Impact Public", self.community, visibility=VISIBILITY_PUBLIC)
		archived = create_space("Impact Old Public", self.community, visibility=VISIBILITY_PUBLIC)
		frappe.db.set_value("GP Project", archived.name, "archived_at", frappe.utils.now())

		self.assertEqual(
			self.visibility_impact(self.community, VISIBILITY_MEMBER_ACCESS)["blocked_by"], ["Impact Public"]
		)
		self.assertEqual(self.visibility_impact(self.community, VISIBILITY_GENERAL)["blocked_by"], [])

		self.save_as_admin(active_pub, visibility=VISIBILITY_GENERAL)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(stored_visibility(self.community), VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(stored_visibility(archived), VISIBILITY_GENERAL)


def add_space_state(user, space):
	user = getattr(user, "name", user)
	team = frappe.db.get_value("GP Project", space.name, "team")
	for doctype in SPACE_STATE_DOCTYPES:
		if frappe.db.exists(doctype, {"user": user, "project": str(space.name)}):
			continue
		values = {"doctype": doctype, "user": user, "project": space.name}
		if doctype != "GP Unread Record":
			values["team"] = team
		previous = frappe.session.user
		frappe.set_user(user)
		try:
			frappe.get_doc(values).insert(ignore_permissions=True)
		finally:
			frappe.set_user(previous)


def space_state(user, space):
	user = getattr(user, "name", user)
	return {
		doctype
		for doctype in SPACE_STATE_DOCTYPES
		if frappe.db.exists(doctype, {"user": user, "project": str(space.name)})
	}
