# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Keep the bundled fixture useful for manual permission testing."""

import json
import os
from itertools import product
from unittest.mock import patch

import frappe

from gameplan.demo.demo import FIXTURE_DIR
from gameplan.demo.seeder import Seeder
from gameplan.permissions import can_manage_community, can_manage_space, can_view_community, can_view_space
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import is_allowed_pair
from gameplan.visibility import (
	COMMUNITY_TIERS,
	SPACE_TIERS,
	VISIBILITY_GENERAL,
	VISIBILITY_PUBLIC,
	find_anonymous_readable_drift,
)


class TestDemoPermissions(GameplanTestCase):
	def setUp(self):
		super().setUp()
		with open(os.path.join(FIXTURE_DIR, "events.jsonl"), encoding="utf-8") as fixture:
			self.events = [json.loads(line) for line in fixture if line.strip()]
		self.seeder = Seeder(FIXTURE_DIR)
		with patch.object(self.seeder, "_file_url", return_value=None):
			for event in self.events:
				if event["type"] in {"user", "community", "space", "archive"}:
					self.seeder._replay(event)
		self.seeder._apply_deferred_archives()
		self.addCleanup(frappe.db.rollback)

	def space(self, key):
		return frappe.get_doc(*self.seeder.refs[key])

	def user(self, slug):
		return self.seeder.users[slug]

	def test_fixture_tier_matrix_logged_out_roles_guests_and_archives(self):
		space_events = [e for e in self.events if e["type"] == "space"]
		combos = set()
		with patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0):
			for e in space_events:
				space = self.space(e["id"])
				comm = frappe.get_doc("GP Team", space.team)
				if not space.archived_at and not comm.archived_at:
					combos.add((comm.visibility, space.visibility))
				expected = (
					space.visibility == VISIBILITY_PUBLIC
					and comm.visibility == VISIBILITY_GENERAL
					and not space.archived_at
					and not comm.archived_at
				)
				self.assertEqual(can_view_space("Guest", space), bool(expected), e["id"])
			self.assertEqual(find_anonymous_readable_drift(), [])
		self.assertEqual(combos, {p for p in product(COMMUNITY_TIERS, SPACE_TIERS) if is_allowed_pair(*p)})
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0):
			for e in space_events:
				self.assertFalse(can_view_space("Guest", self.space(e["id"])))

		# Member, nonmember, global admin, and community admin read/manage boundaries.
		priya, dev, sam, maya, chloe, felix = (
			self.user(u) for u in ("priya", "dev", "sam", "maya", "chloe", "felix")
		)
		for fn, u, target, expected in (
			(can_view_community, dev, "studio", False),
			(can_view_space, dev, self.space("announcements"), False),
			(can_view_space, dev, self.space("watercooler"), False),
			(can_view_community, priya, "studio", True),
			(can_view_space, priya, self.space("announcements"), True),
			(can_manage_space, priya, self.space("announcements"), False),
			(can_view_community, priya, "marketing-hub", True),
			(can_view_space, priya, self.space("player-feedback"), True),
			(can_view_space, priya, self.space("creators-press"), True),
			(can_view_space, priya, self.space("marketing"), False),
			(can_view_space, priya, self.space("audio-music"), False),
			(can_view_space, sam, self.space("audio-music"), True),
			(can_manage_space, sam, self.space("audio-music"), True),
			(can_manage_community, chloe, "marketing-hub", True),
			(can_manage_community, chloe, "common-room", False),
			(can_manage_space, chloe, self.space("player-feedback"), True),
			(can_manage_space, chloe, self.space("creators-press"), True),
			(can_manage_space, chloe, self.space("game-design"), False),
			(can_view_community, felix, "studio", True),
			(can_view_community, felix, "marketing-hub", False),
			(can_manage_community, felix, "studio", False),
		):
			self.assertEqual(fn(u, target), expected, f"{fn.__name__}({u}, {target})")
		for comm in ("common-room", "studio", "marketing-hub", "project-bluebird"):
			self.assertTrue(can_manage_community(maya, comm))
		for key in ("engineering", "audio-music", "announcements", "watercooler"):
			self.assertTrue(can_view_space(felix, self.space(key)), key)
			self.assertFalse(can_manage_space(felix, self.space(key)), key)
		for key in ("marketing", "player-feedback", "creators-press", "pitch-room", "prototype-builds"):
			self.assertFalse(can_view_space(felix, self.space(key)), key)
		with self.as_user(felix):
			frappe.get_doc("GP Team", "studio").as_dict()
		with patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0):
			self.assertTrue(can_view_space(felix, self.space("releases")))
			self.assertTrue(can_view_space(felix, self.space("qa-playtests")))
			self.assertFalse(can_view_space("Guest", self.space("qa-playtests")))
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0):
			self.assertFalse(can_view_space(felix, self.space("releases")))
			self.assertTrue(can_view_space(felix, self.space("engineering")))

		# Archived spaces are readable to members but reject new content.
		qa = self.space("qa-playtests")
		self.assertTrue(qa.archived_at)
		self.assertTrue(frappe.db.get_value("GP Team", "project-bluebird", "archived_at"))
		with self.as_user(dev):
			self.assertTrue(can_view_space(dev, qa))
			with self.assertRaises(frappe.ValidationError):
				frappe.get_doc(
					doctype="GP Discussion", title="Archived test", content="<p>Test</p>", project=qa.name
				).insert()

	def test_live_revocations_moves_tier_changes_and_archives_update_access(self):
		felix, sam = self.user("felix"), self.user("sam")
		grants = frappe.get_all("GP Guest Access", filters={"user": felix, "team": "studio"}, pluck="name")
		self.assertTrue(grants)
		for grant in grants:
			frappe.delete_doc("GP Guest Access", grant)
		self.assertFalse(can_view_community(felix, "studio"))
		self.assertFalse(can_view_space(felix, self.space("announcements")))
		self.assertFalse(can_view_space(felix, self.space("watercooler")))

		audio = self.space("audio-music")
		self.assertTrue(can_view_space(sam, audio))
		audio.remove_member(sam)
		self.assertFalse(can_view_space(sam, audio))
		self.assertFalse(can_manage_space(sam, audio))

		with patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0):
			space = self.space("game-design")
			self.assertTrue(can_view_space("Guest", space))
			with self.assertRaises(frappe.ValidationError):
				space.move_to_team("studio")
			self.assertTrue(can_view_space("Guest", self.space("game-design")))
			for tier, expected in ((VISIBILITY_GENERAL, False), (VISIBILITY_PUBLIC, True)):
				space = self.space("game-design")
				space.visibility = tier
				space.save()
				self.assertEqual(can_view_space("Guest", self.space("game-design")), expected)
			comm = frappe.get_doc("GP Team", "common-room")
			comm.archive()
			self.assertFalse(can_view_community("Guest", comm))
			self.assertFalse(can_view_space("Guest", self.space("game-design")))
			comm.unarchive()
			self.assertTrue(can_view_space("Guest", self.space("game-design")))
			self.assertEqual(find_anonymous_readable_drift(), [])
