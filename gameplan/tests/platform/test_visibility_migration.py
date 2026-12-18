# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Backfill preserves access: private -> Member Access, public -> General, never Public."""

from pathlib import Path

import frappe
from frappe.utils import cint, get_datetime

from gameplan.patches.backfill_visibility_from_is_private import execute as backfill_visibility
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_space
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
	VISIBILITY_TIERS,
)

LEGACY_PRIVACY_REFERENCES = {
	"gameplan/patches/backfill_visibility_from_is_private.py": 5,
	"gameplan/visibility.py": 3,
	"gameplan/demo/seeder.py": 3,
	"gameplan/tests/platform/test_demo_fixture.py": 2,
	"gameplan/public_payload.py": 2,
	"gameplan/gameplan/doctype/gp_project/gp_project.json": 2,
	"gameplan/gameplan/doctype/gp_team/gp_team.json": 2,
	"frontend/src/types/doctypes.ts": 2,
	"gameplan/gameplan/doctype/gp_project/patches/migrate_members_from_team.py": 1,
	"gameplan/gameplan/doctype/gp_user_profile/gp_user_profile.py": 1,
	"gameplan/migrate_from_discourse/__init__.py": 1,
	"gameplan/api.py": 3,
	"gameplan/tests/platform/test_api_endpoints.py": 1,
	"gameplan/mixins/attachments.py": 2,
	"gameplan/tests/platform/test_attachments.py": 2,
	"gameplan/tests/features/test_drafts.py": 1,
	"gameplan/tests/permissions/test_public_read.py": 4,
	"gameplan/tests/platform/test_profile_image_ownership.py": 4,
}
SOURCE_SUFFIXES = {".py", ".ts", ".vue", ".js", ".json", ".jsonl"}


def find_visibility_backfill_mismatches() -> list[str]:
	mismatches = []
	for doctype in ("GP Team", "GP Project"):
		for row in frappe.qb.get_query(doctype, fields=["name", "visibility", "is_private"]).run(
			as_dict=True
		):
			if row.visibility not in VISIBILITY_TIERS:
				mismatches.append(f"{doctype} {row.name}: visibility is {row.visibility!r}")
			elif row.visibility == VISIBILITY_PUBLIC:
				mismatches.append(f"{doctype} {row.name}: backfilled to Anonymous")
			elif (row.visibility == VISIBILITY_MEMBER_ACCESS) != bool(cint(row.is_private)):
				mismatches.append(
					f"{doctype} {row.name}: visibility is {row.visibility}"
					f" but is_private was {row.is_private}"
				)
	return mismatches


def set_raw(doc, **values):
	frappe.db.set_value(doc.doctype, doc.name, values, update_modified=False)


class TestVisibilityMigration(GameplanTestCase):
	def test_backfill_maps_is_private_never_publishes_and_reports_mismatches(self):
		open_comm, closed_comm = create_community("Backfill Open"), create_community("Backfill Closed")
		open_space, closed_space = (
			create_space("Open Space", open_comm),
			create_space("Closed Space", open_comm),
		)
		rows = {open_comm: 0, closed_comm: 1, open_space: 0, closed_space: 1}
		for doc, is_private in rows.items():
			set_raw(doc, is_private=is_private, visibility=None)
		self.assertTrue(find_visibility_backfill_mismatches())

		backfill_visibility()
		for doc, is_private in rows.items():
			expected = VISIBILITY_MEMBER_ACCESS if is_private else VISIBILITY_GENERAL
			self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, "visibility"), expected)
		for doctype in ("GP Team", "GP Project"):
			self.assertFalse(frappe.db.exists(doctype, {"visibility": VISIBILITY_PUBLIC}))
		self.assertEqual(find_visibility_backfill_mismatches(), [])

		set_raw(open_comm, visibility=None)
		set_raw(closed_comm, visibility=VISIBILITY_GENERAL)
		set_raw(open_space, visibility=VISIBILITY_PUBLIC)
		mismatches = find_visibility_backfill_mismatches()
		self.assertEqual(len(mismatches), 3, mismatches)
		for needle in ("visibility is None", "but is_private was 1", "backfilled to Anonymous"):
			self.assertTrue(any(needle in m for m in mismatches), needle)

	def test_new_records_legacy_flags_audit_stamps_and_fail_closed_missing_tiers(self):
		# Defaults for direct inserts, data imports, and legacy is_private=0; refuse is_private=1.
		comm = frappe.get_doc(doctype="GP Team", title="Default Tier Community").insert(
			ignore_permissions=True
		)
		space = frappe.get_doc(doctype="GP Project", title="Default Tier Space", team=comm.name).insert(
			ignore_permissions=True
		)
		general = frappe.db.get_value("GP Project", {"team": comm.name, "title": "General"}, "visibility")
		self.assertEqual((comm.visibility, space.visibility, general), (VISIBILITY_GENERAL,) * 3)

		frappe.flags.in_import = True
		try:
			imported = frappe.get_doc(doctype="GP Project", title="Imported Space", team=comm.name).insert(
				ignore_permissions=True
			)
		finally:
			frappe.flags.in_import = False
		zero_space = frappe.get_doc(
			doctype="GP Project", title="Legacy Zero Space", team=comm.name, is_private=0
		).insert(ignore_permissions=True)
		self.assertEqual(
			(imported.visibility, zero_space.visibility), (VISIBILITY_GENERAL, VISIBILITY_GENERAL)
		)
		for doctype, values in (
			("GP Team", {"title": "Legacy Flag Community"}),
			("GP Project", {"title": "Legacy Flag Space", "team": comm.name}),
		):
			with self.subTest(doctype=doctype), self.assertRaises(frappe.ValidationError):
				frappe.get_doc(doctype=doctype, is_private=1, **values).insert(ignore_permissions=True)

		# Audit stamps on creation and direct saves; untouched tier preserves stamp.
		with self.as_user(self.admin):
			stamped = frappe.get_doc(doctype="GP Team", title="Stamped Community").insert()
		self.assertEqual(stamped.visibility_set_by, self.admin.name)
		self.assertIsNotNone(stamped.visibility_set_at)

		untouched = create_community("Untouched Tier Community")
		stamped_at = untouched.visibility_set_at
		with self.as_user(self.admin):
			untouched.reload()
			untouched.title = "Renamed, same tier"
			untouched.save()
		self.assertEqual(get_datetime(untouched.visibility_set_at), get_datetime(stamped_at))
		self.assertNotEqual(untouched.visibility_set_by, self.admin.name)
		with self.as_user(self.admin):
			for doc in (comm, space):
				doc.reload()
				doc.visibility = VISIBILITY_MEMBER_ACCESS
				doc.save()
				self.assertEqual(doc.visibility_set_by, self.admin.name)

		# Missing tiers fail closed for spaces and communities; uncategorized space stays open.
		no_tier_host = create_community("No Tier Host", members=[self.member, self.second_member])
		no_tier_space = create_space("No Tier Space", no_tier_host, members=[self.member])
		set_raw(no_tier_space, visibility=None)
		self.assert_allowed(no_tier_space, "read", self.member)
		self.assert_not_allowed(no_tier_space, "read", self.second_member)
		with self.as_user(self.second_member):
			self.assertNotIn(no_tier_space.name, frappe.get_list("GP Project", pluck="name"))

		uncat = frappe.get_doc(doctype="GP Project", title="Uncategorized Space").insert(
			ignore_permissions=True
		)
		self.assertIsNone(uncat.team)
		self.assert_allowed(uncat, "read", self.second_member)

		no_tier_comm = create_community("No Tier Community", members=[self.member])
		set_raw(no_tier_comm, visibility=None)
		self.assert_allowed(no_tier_comm, "read", self.member)
		self.assert_not_allowed(no_tier_comm, "read", self.second_member)
		with self.as_user(self.second_member):
			self.assertNotIn(no_tier_comm.name, frappe.get_list("GP Team", pluck="name"))

	def test_nothing_new_reads_or_writes_is_private(self):
		repo, this_file, found = Path(frappe.get_app_path("gameplan")).parent, Path(__file__).resolve(), {}
		for base in ("gameplan", "frontend/src"):
			for path in (repo / base).rglob("*"):
				if (
					path.suffix not in SOURCE_SUFFIXES
					or "__pycache__" in path.parts
					or path.resolve() == this_file
					or (repo / "gameplan" / "public") in path.parents
				):
					continue
				if count := path.read_text(errors="ignore").count("is_private"):
					found[path.relative_to(repo).as_posix()] = count
		self.assertEqual(found, LEGACY_PRIVACY_REFERENCES)
