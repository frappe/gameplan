# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Who may open Gameplan: the /g gate and the `can_access_gameplan` endpoint.

A signed-in user with no Gameplan role gets a 403, not the SPA. Every Gameplan doctype
grants read to a Gameplan role, so such a user is denied on the first list call the SPA
makes. The frontend cannot tell that 403 apart from an empty result: it reads the site as
brand new and shows onboarding, which then fails on create. Users land in this state
through OAuth, which mints a Website User with no role.
"""

import frappe
from frappe.utils import set_request
from frappe.website.serve import get_response

from gameplan.api import can_access_gameplan
from gameplan.roles import has_app_access
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_user
from gameplan.www.g import require_app_access


class TestAppAccess(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.roleless = create_user("roleless@example.com", "Roleless")

	def test_access_follows_the_gameplan_roles(self):
		system_manager = create_user("api-system-manager@example.com", "System Manager", "System Manager")
		for user, allowed in (
			("Administrator", True),
			(self.admin, True),
			(self.member, True),
			(self.guest, True),
			(self.roleless, False),
		):
			with self.subTest(user=getattr(user, "name", user)):
				self.assertIs(has_app_access(getattr(user, "name", user)), allowed)
				with self.as_user(user):
					self.assertIs(can_access_gameplan(), allowed)
		with self.as_user(system_manager):
			self.assertIs(can_access_gameplan(), True)
		with self.as_user("Guest"):
			self.assertIs(can_access_gameplan(), False)

		self.restore_users_after_test(self.member)
		user = frappe.get_doc("User", self.member.name)
		user.append("block_modules", {"module": "Gameplan"})
		user.save(ignore_permissions=True)
		with self.as_user(user):
			self.assertIs(can_access_gameplan(), False)

	def test_the_gate_lets_members_and_logged_out_visitors_through(self):
		with self.as_user(self.roleless), self.assertRaises(frappe.PermissionError):
			require_app_access()
		with self.as_user(self.member):
			require_app_access()
		# Someone who has not signed in yet must reach the SPA, which sends them to
		# /login. Telling them they lack a role would be both wrong and a dead end.
		with self.as_user("Guest"):
			require_app_access()

	def test_g_responds_403_with_the_message(self):
		# NotPermittedPage builds its login link from `frappe.request.path`, and a unit
		# test has no bound request. `set_request` is frappe's own helper for calling the
		# renderer outside HTTP (see frappe.utils.get_html_for_route). Delete it again
		# afterwards: frappe.local outlives the transaction rollback, so a request left
		# bound here would change how a later test in the same shard behaves.
		#
		# Only the denied path is driven through the real renderer. `get_context` calls
		# frappe.db.commit() once it is past the gate, which would write this test's
		# changes onto the site for good; the throw lands before that line.
		set_request(method="GET", path="/g")
		self.addCleanup(delattr, frappe.local, "request")

		with self.as_user(self.roleless):
			response = get_response("/g")

		self.assertEqual(response.status_code, 403)
		self.assertIn("Ask a Gameplan Admin to invite you", response.get_data(as_text=True))
