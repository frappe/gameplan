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


class TestTheRule(GameplanTestCase):
	def test_a_member_cannot_publish_a_private_space_by_writing_the_computed_flag(self):
		space = create_space(
			"Submitted Public Flag",
			create_community("Submitted Flag Community"),
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		with (
			self.as_user(self.member),
			local_values(form_dict=frappe._dict(is_anonymous_readable=1)),
		):
			update_doc("GP Project", str(space.name))
		self.assertFalse(readable(space))

	def test_only_a_public_space_in_a_general_community_qualifies(self):
		for (community_tier, space_tier), space in create_visibility_matrix("Rule").items():
			with self.subTest(community=community_tier, space=space_tier):
				self.assertEqual(
					readable(space),
					community_tier == VISIBILITY_GENERAL and space_tier == VISIBILITY_PUBLIC,
				)

	def test_a_public_space_cannot_be_created_in_a_member_access_community(self):
		closed = create_community("Rule Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			create_space("Rule Closed Public Space", closed, visibility=VISIBILITY_PUBLIC)

	def test_a_new_space_with_default_settings_does_not_qualify(self):
		space = create_space("Rule Default Space", create_community("Rule Default Community"))

		self.assertFalse(readable(space))

	def test_a_space_outside_every_community_never_qualifies(self):
		space = frappe.get_doc(
			doctype="GP Project", title="Rule Uncategorized Space", visibility=VISIBILITY_PUBLIC
		).insert(ignore_permissions=True)

		self.assertIsNone(space.team)
		self.assertFalse(readable(space))

	def test_a_value_set_by_hand_is_corrected_on_the_next_save(self):
		space = create_space("Rule Hand Set Space", create_community("Rule Hand Set Community"))
		frappe.db.set_value("GP Project", space.name, "is_anonymous_readable", 1)

		self.save_as_admin(space, visibility=VISIBILITY_MEMBER_ACCESS)

		self.assertFalse(readable(space))


class TestItFollowsEveryChange(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Follow Community", visibility=VISIBILITY_GENERAL)
		self.space = create_space("Follow Space", self.community, visibility=VISIBILITY_PUBLIC)
		self.sibling = create_space("Follow Sibling", self.community, visibility=VISIBILITY_PUBLIC)
		self.assertTrue(readable(self.space))

	def test_changing_the_space_tier(self):
		self.save_as_admin(self.space, visibility=VISIBILITY_GENERAL)
		self.assertFalse(readable(self.space))

		self.save_as_admin(self.space, visibility=VISIBILITY_PUBLIC)
		self.assertTrue(readable(self.space))

	def test_a_community_with_public_spaces_cannot_be_closed(self):
		with self.assertRaises(frappe.ValidationError):
			self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertTrue(readable(self.space))
		self.assertTrue(readable(self.sibling))

		self.save_as_admin(self.space, visibility=VISIBILITY_GENERAL)
		self.save_as_admin(self.sibling, visibility=VISIBILITY_GENERAL)
		self.save_as_admin(self.community, visibility=VISIBILITY_MEMBER_ACCESS)
		self.assertFalse(readable(self.space))

	def test_archiving_and_unarchiving_the_space(self):
		self.run_as_admin(self.space, "archive")
		self.assertFalse(readable(self.space))
		self.assertTrue(readable(self.sibling))

		self.run_as_admin(self.space, "unarchive")
		self.assertTrue(readable(self.space))

	def test_archiving_and_unarchiving_the_community(self):
		# Archiving a community does not archive its spaces, so the cascade does the work.
		self.run_as_admin(self.community, "archive")
		self.assertFalse(readable(self.space))
		self.assertFalse(readable(self.sibling))

		self.run_as_admin(self.community, "unarchive")
		self.assertTrue(readable(self.space))
		self.assertTrue(readable(self.sibling))

	def test_moving_the_space_to_another_community(self):
		other = create_community("Follow Other Community", visibility=VISIBILITY_GENERAL)
		self.run_as_admin(self.space, "move_to_team", other.name)
		self.assertTrue(readable(self.space))

		closed = create_community("Follow Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.ValidationError):
			self.run_as_admin(self.space, "move_to_team", closed.name)
		self.assertTrue(readable(self.space))

	def test_the_flag_never_drifts_across_a_sequence_of_changes(self):
		other = create_community("Follow Other Community", visibility=VISIBILITY_GENERAL)
		steps = [
			(self.save_as_admin, self.space, {"visibility": VISIBILITY_MEMBER_ACCESS}),
			(self.run_as_admin, self.community, ("archive",)),
			(self.run_as_admin, self.sibling, ("move_to_team", other.name)),
			(self.save_as_admin, self.sibling, {"visibility": VISIBILITY_GENERAL}),
			(self.run_as_admin, self.community, ("unarchive",)),
			(self.save_as_admin, self.space, {"visibility": VISIBILITY_PUBLIC}),
			(self.run_as_admin, self.sibling, ("archive",)),
			(self.save_as_admin, self.space, {"visibility": VISIBILITY_GENERAL}),
		]
		for step, doc, arguments in steps:
			if isinstance(arguments, dict):
				step(doc, **arguments)
			else:
				step(doc, *arguments)
			self.assertEqual(find_anonymous_readable_drift(), [], f"after {step.__name__}{arguments}")


class TestPublicImpact(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Public Impact Community", visibility=VISIBILITY_GENERAL)
		self.space = create_space("Public Impact Space", self.community)
		for index in range(2):
			create_discussion(f"Public Impact Discussion {index}", self.space, owner=self.member)

	def test_publishing_a_space_counts_the_discussions_made_public(self):
		impact = self.visibility_impact(self.space, VISIBILITY_PUBLIC)

		self.assertEqual(impact["discussions_made_public"], 2)
		self.assertEqual(impact["discussions_no_longer_public"], 0)
		self.assertFalse(readable(self.space))

	def test_a_space_in_a_member_access_community_publishes_nothing(self):
		closed = create_community("Public Impact Closed Community", visibility=VISIBILITY_MEMBER_ACCESS)
		space = create_space("Public Impact Closed Space", closed)
		create_discussion("Public Impact Closed Discussion", space, owner=self.member)

		self.assertEqual(self.visibility_impact(space, VISIBILITY_PUBLIC)["discussions_made_public"], 0)

	def test_unpublishing_a_space_counts_the_discussions_no_longer_public(self):
		self.save_as_admin(self.space, visibility=VISIBILITY_PUBLIC)

		impact = self.visibility_impact(self.space, VISIBILITY_GENERAL)

		self.assertEqual(impact["discussions_no_longer_public"], 2)
		self.assertTrue(impact["leaving_public"])
		self.assertTrue(readable(self.space))
