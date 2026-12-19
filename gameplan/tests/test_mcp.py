import frappe
from frappe.tests import IntegrationTestCase

from gameplan.mcp import AGENT_INSTRUCTIONS, AGENT_INSTRUCTIONS_HEADING, sync_agent_instructions


class TestAgentInstructions(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		if not frappe.get_meta("System Settings").has_field("agent_instructions"):
			self.skipTest("This Frappe version has no MCP agent instructions")

	def set_instructions(self, value):
		frappe.db.set_single_value("System Settings", "agent_instructions", value)

	def get_instructions(self):
		return frappe.db.get_single_value("System Settings", "agent_instructions")

	def test_fills_empty_instructions_and_appends_to_admin_text(self):
		self.assertNotIn("\n\n", AGENT_INSTRUCTIONS)
		self.set_instructions("")
		sync_agent_instructions()
		self.assertEqual(self.get_instructions(), AGENT_INSTRUCTIONS)

		self.set_instructions("Frappe CRM tracks sales.")
		sync_agent_instructions()
		sync_agent_instructions()
		self.assertEqual(self.get_instructions(), f"Frappe CRM tracks sales.\n\n{AGENT_INSTRUCTIONS}")

	def test_replaces_outdated_gameplan_block_and_keeps_admin_text(self):
		outdated = f"{AGENT_INSTRUCTIONS_HEADING}\n- An old rule."
		self.set_instructions(f"Frappe CRM tracks sales.\n\n{outdated}\n\nAlways answer in English.")
		sync_agent_instructions()
		sync_agent_instructions()
		self.assertEqual(
			self.get_instructions(),
			f"Frappe CRM tracks sales.\n\n{AGENT_INSTRUCTIONS}\n\nAlways answer in English.",
		)
