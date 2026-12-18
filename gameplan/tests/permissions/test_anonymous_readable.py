# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Saves recompute public readability from both tiers and archive states, excluding the site switch."""

import frappe
from frappe.api.v2 import update_doc

from gameplan.tests.base import GameplanTestCase, local_values
from gameplan.tests.fixtures import (
	create_community,
	create_discussion,
	create_space,
	create_visibility_matrix,
)
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
	find_anonymous_readable_drift,
)


def readable(space):
	return bool(frappe.db.get_value("GP Project", space.name, "is_anonymous_readable"))


class TestAnonymousReadable(GameplanTestCase):
	def test_rule_placement_defaults_and_spoofing_protection(self):
		for (community_tier, space_tier), space in create_visibility_matrix("Rule").items():
			self.assertEqual(
				readable(space), community_tier == VISIBILITY_GENERAL and space_tier == VISIBILITY_PUBLIC
			)

		closed = create_community("Rule Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			create_space("Rule Closed Public Space", closed, visibility=VISIBILITY_PUBLIC)

		open_comm = create_community("Rule Default Community")
		default_space = create_space("Rule Default Space", open_comm)
		self.assertFalse(readable(default_space))
		frappe.db.set_value("GP Project", default_space.name, "is_anonymous_readable", 1)
		self.save_as_admin(default_space, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(default_space))

		uncategorized = frappe.get_doc(
			doctype="GP Project", title="Rule Uncategorized Space", visibility=VISIBILITY_PUBLIC
		).insert(ignore_permissions=True)
		self.assertIsNone(uncategorized.team)
		self.assertFalse(readable(uncategorized))

		private = create_space(
			"Submitted Public Flag", open_comm, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		with self.as_user(self.member), local_values(form_dict=frappe._dict(is_anonymous_readable=1)):
			update_doc("GP Project", str(private.name))
		self.assertFalse(readable(private))

	def test_flag_follows_tier_archive_and_move_changes_without_drift(self):
		community = create_community("Follow Community", visibility=VISIBILITY_GENERAL)
		space = create_space("Follow Space", community, visibility=VISIBILITY_PUBLIC)
		sibling = create_space("Follow Sibling", community, visibility=VISIBILITY_PUBLIC)
		self.assertTrue(readable(space))

		# Closing community blocked while active Public spaces remain.
		with self.assertRaises(frappe.ValidationError):
			self.save_as_admin(community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertTrue(readable(space) and readable(sibling))

		# Space archive/unarchive and community archive/unarchive cascade.
		self.run_as_admin(space, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, True))
		self.run_as_admin(space, "unarchive")
		self.run_as_admin(community, "archive")
		self.assertEqual((readable(space), readable(sibling)), (False, False))
		self.run_as_admin(community, "unarchive")
		self.assertEqual((readable(space), readable(sibling)), (True, True))

		# Moves to open vs closed community, and drift check across a sequence of changes.
		other = create_community("Follow Other Community", visibility=VISIBILITY_GENERAL)
		closed = create_community("Follow Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			self.run_as_admin(space, "move_to_team", closed.name)
		self.run_as_admin(space, "move_to_team", other.name)
		self.assertTrue(readable(space))

		for step, doc, args in (
			(self.save_as_admin, space, {"visibility": VISIBILITY_MEMBER_ACCESS}),
			(self.run_as_admin, community, ("archive",)),
			(self.run_as_admin, sibling, ("move_to_team", other.name)),
			(self.save_as_admin, sibling, {"visibility": VISIBILITY_GENERAL}),
			(self.run_as_admin, community, ("unarchive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_PUBLIC}),
			(self.run_as_admin, sibling, ("archive",)),
			(self.save_as_admin, space, {"visibility": VISIBILITY_GENERAL}),
		):
			step(doc, **args) if isinstance(args, dict) else step(doc, *args)
			self.assertEqual(find_anonymous_readable_drift(), [], f"after {step.__name__}{args}")

		# Once Public spaces are demoted, closing community succeeds.
		self.save_as_admin(community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(space))

	def test_public_impact_counts_discussions_published_and_unpublished(self):
		community = create_community("Public Impact Community", visibility=VISIBILITY_GENERAL)
		space = create_space("Public Impact Space", community)
		for index in range(2):
			create_discussion(f"Public Impact Discussion {index}", space, owner=self.member)

		pub = self.visibility_impact(space, VISIBILITY_PUBLIC)
		self.assertEqual((pub["discussions_made_public"], pub["discussions_no_longer_public"]), (2, 0))
		self.assertFalse(readable(space))

		self.save_as_admin(space, visibility=VISIBILITY_PUBLIC)
		unpub = self.visibility_impact(space, VISIBILITY_GENERAL)
		self.assertEqual((unpub["discussions_no_longer_public"], unpub["leaving_public"]), (2, True))
		self.assertTrue(readable(space))

		closed = create_community("Public Impact Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		closed_space = create_space("Public Impact Closed Space", closed)
		create_discussion("Public Impact Closed Discussion", closed_space, owner=self.member)
		self.assertEqual(
			self.visibility_impact(closed_space, VISIBILITY_PUBLIC)["discussions_made_public"], 0
		)
