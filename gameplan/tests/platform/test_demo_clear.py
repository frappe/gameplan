# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""What the demo loader keeps, and what it turns off while it replays."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from gameplan.badges import catalog
from gameplan.demo import demo
from gameplan.trust_levels import config


class TestDemoClear(IntegrationTestCase):
	def setUp(self):
		catalog.sync()

	def tearDown(self):
		frappe.flags.seeding_demo = False
		frappe.db.rollback()

	def test_clear_keeps_the_badge_catalog(self):
		before = frappe.db.count("GP Badge")
		self.assertTrue(before)
		# clear() commits. Patched, so the rollback in tearDown undoes the deletes.
		with patch("frappe.db.commit"), patch.object(demo, "_delete_demo_files"):
			demo.clear(force=True)
		self.assertEqual(frappe.db.count("GP Badge"), before)

	def test_badges_from_the_scheduler_are_not_real_data(self):
		with patch.object(demo, "_cleared_doctypes", return_value=["GP User Badge"]):
			frappe.get_doc(
				doctype="GP User Badge", user="Administrator", badge=frappe.db.get_value("GP Badge", {})
			).db_insert()
			self.assertFalse(demo._has_real_data())

	def test_trust_levels_are_off_while_the_demo_replays(self):
		frappe.db.set_single_value("GP Trust Settings", "enabled", 1)
		frappe.clear_document_cache("GP Trust Settings", "GP Trust Settings")
		self.assertTrue(config().enabled)
		frappe.flags.seeding_demo = True
		self.assertFalse(config().enabled)
