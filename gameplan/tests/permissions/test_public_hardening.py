# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Hardening around public access: rate limits, robots.txt and the pre-flight audit."""

import itertools
from unittest.mock import patch

import frappe

from gameplan.public_access import ANONYMOUS_RATE_LIMITS, limit_anonymous_request_rate
from gameplan.public_access_audit import audit_public_access, public_access_audit
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_space
from gameplan.tests.fixtures import public_access as switched
from gameplan.tests.permissions.test_anonymous_access import GUEST_REACHABLE_ENDPOINTS
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC
from gameplan.www.robots import gameplan_robots_rules
from gameplan.www.robots import get_context as robots_context

ANONYMOUS = "Guest"
NOT_RATE_LIMITED = {
	"gameplan.api.get_user_info": "refuses anonymous callers outright",
	"gameplan.api.accept_invitation": "an invitation link; frappe's login limits cover it",
	"gameplan.email_digest.open_digest_preferences": "a signed link from a digest email",
	"gameplan.www.g.get_context_for_dev": "refuses unless developer_mode",
	"gameplan.public_access.realtime_has_permission": (
		"called by the socket server, from its own address, for every socket at once"
	),
	"gameplan.guest_payload.can_view_presence": "socket identity check; returns false to anonymous callers",
}
_ips = (f"203.0.113.{n}" for n in itertools.count(1))


class TestRateLimits(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.ip = next(_ips)

	def request(self, path, *, user=ANONYMOUS, ip=None, method="GET"):
		with self.as_request(path, method=method, user=user, request_ip=ip or self.ip):
			limit_anonymous_request_rate()

	def limited_to(self, limit, key="gameplan.api.public_file"):
		return patch.dict(ANONYMOUS_RATE_LIMITS, {key: limit})

	def test_rate_limits_enforced_per_ip_endpoint_and_documents_while_leaving_members_alone(self):
		self.assertIn(
			"gameplan.public_access.limit_anonymous_request_rate", frappe.get_hooks("before_request")
		)
		with self.limited_to(2), self.limited_to(2, "gameplan.public_lists.comments"):
			for _ in range(2):
				self.request("/api/method/gameplan.api.public_file")
			with self.assertRaises(frappe.RateLimitExceededError):
				self.request("/api/v2/method/gameplan.api.public_file")
			self.request("/api/method/gameplan.api.public_file", ip=next(_ips))
			self.request("/api/v2/method/gameplan.public_lists.comments")

		with self.limited_to(1, "document"):
			self.request("/api/v2/document/GP Discussion/1")
			for path in (
				"/api/v2/document/GP Comment/1",
				"/api/v2/document/GP Discussion/1/method/thread_reactions",
			):
				with self.assertRaises(frappe.RateLimitExceededError):
					self.request(path)

		with self.limited_to(1):
			for _ in range(5):
				self.request("/api/method/gameplan.api.public_file", user=self.member.name)
		with self.limited_to(0):
			for _ in range(5):
				self.request("/api/method/login", method="POST")
				self.request("/g/community/x/space/1/discussions")

	def test_every_public_read_endpoint_is_limited(self):
		reads = set(GUEST_REACHABLE_ENDPOINTS) - set(NOT_RATE_LIMITED)
		reads.remove("gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions")
		self.assertLessEqual(reads, set(ANONYMOUS_RATE_LIMITS), "add a rate limit for each new public read")
		self.assertLessEqual(set(ANONYMOUS_RATE_LIMITS) - {"document"}, set(GUEST_REACHABLE_ENDPOINTS))


class TestRobotsAndAudit(GameplanTestCase):
	def setUp(self):
		super().setUp()
		community = create_community("Hardening Community", visibility=VISIBILITY_GENERAL)
		self.public_space = create_space("Hardening Public", community, visibility=VISIBILITY_PUBLIC)
		self.general_space = create_space("Hardening General", community)
		create_discussion("Hardening Discussion", self.public_space)
		self.allow = f"Allow: /g/community/{community.name}/space/{self.public_space.name}/"

	def test_robots_txt_allows_only_live_public_spaces_and_preserves_site_rules(self):
		with switched():
			lines = gameplan_robots_rules().splitlines()
		self.assertIn(self.allow, lines)
		self.assertFalse(any(f"/space/{self.general_space.name}/" in line for line in lines))
		self.assertEqual(lines[-1], "Disallow: /g/")
		self.assertLess(lines.index(self.allow), lines.index("Disallow: /g/"))
		with switched(False):
			self.assertNotIn("Allow:", gameplan_robots_rules())
		with patch.object(frappe.db, "get_single_value", return_value="User-agent: *\nDisallow: /private/"):
			robots_txt = robots_context(frappe._dict())["robots_txt"]
		self.assertTrue(robots_txt.startswith("User-agent: *\nDisallow: /private/"))
		self.assertIn("Disallow: /g/", robots_txt)

		self.public_space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with switched():
			self.assertNotIn(self.allow, gameplan_robots_rules())

	def test_public_access_audit_reports_state_problems_and_cli_exit(self):
		with switched():
			report = public_access_audit()
		spaces = {space.name: space for space in report.spaces}
		self.assertEqual(spaces[self.public_space.name].public_discussions, 1)
		self.assertEqual(spaces[self.general_space.name].public_discussions, 0)
		self.assertEqual(spaces[self.public_space.name].visibility_set_by, "Administrator")
		self.assertTrue(report.public_access_enabled)

		for role in ("Gameplan Member", "Gameplan Admin", "System Manager"):
			frappe.db.set_single_value("Portal Settings", "default_role", role)
			self.assertTrue(any(role in p for p in public_access_audit().problems))
		with patch("builtins.print"), self.assertRaises(frappe.ValidationError):
			audit_public_access()

		frappe.db.set_single_value("Portal Settings", "default_role", "Gameplan Guest")
		self.assertEqual(public_access_audit().problems, [])
		with patch("builtins.print") as printed:
			audit_public_access()
		self.assertIn("No problems found", str(printed.call_args_list[-1]))

		frappe.db.set_value("GP Project", self.general_space.name, "is_anonymous_readable", 1)
		self.assertTrue(any(str(self.general_space.name) in p for p in public_access_audit().problems))
