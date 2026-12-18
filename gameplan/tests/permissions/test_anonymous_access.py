# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous access surface: roles, endpoints, rate limits, robots.txt, and pre-flight audit."""

import itertools
from unittest.mock import patch

import frappe
from frappe.permissions import rights as DOCPERM_RIGHTS

import gameplan
from gameplan import api, command_palette
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.public_access import (
	ANONYMOUS_RATE_LIMITS,
	PUBLIC_ACCESS_CONFIG_KEY,
	audit_public_access,
	limit_anonymous_request_rate,
	public_access_audit,
	public_access_enabled,
	website_home_page,
)
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
)
from gameplan.tests.fixtures import public_access as switched
from gameplan.tests.test_get_request_transactions import discover_whitelisted_endpoints
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC
from gameplan.www.robots import gameplan_robots_rules
from gameplan.www.robots import get_context as robots_context

ANONYMOUS = "Guest"
ANONYMOUS_READABLE_DOCTYPES = frozenset({"GP Team", "GP Project", "GP Discussion", "GP Comment", "GP Poll"})
ANONYMOUS_RIGHTS = frozenset({"read", "select"})
_ips = (f"203.0.113.{n}" for n in itertools.count(1))

GUEST_REACHABLE_ENDPOINTS = {
	"gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions": "totals only",
	"gameplan.api.search_sqlite": "public discussions/comments only",
	"gameplan.api.get_search_filter_options": "public space/community facets only",
	"gameplan.api.get_user_info": "throws AuthenticationError for anonymous",
	"gameplan.api.accept_invitation": "invitation email link",
	"gameplan.email_digest.open_digest_preferences": "signed digest link",
	"gameplan.www.g.get_context_for_dev": "throws unless developer_mode",
	"gameplan.gameplan.doctype.gp_discussion.api.get_discussions": "public feed",
	"gameplan.api.get_public_user_info": "public author names and avatars",
	"gameplan.public_access.realtime_has_permission": "socket permission guard",
	"gameplan.public_payload.can_view_presence": "returns false to anonymous",
	"gameplan.api.public_file": "private File attached to readable public doc",
	"gameplan.public_lists.communities": "public list",
	"gameplan.public_lists.spaces": "public list",
	"gameplan.public_lists.comments": "public list",
	"gameplan.public_lists.polls": "public list",
	"gameplan.share_cards.image": "share image of one public discussion",
}
NOT_RATE_LIMITED = {
	"gameplan.api.get_user_info",
	"gameplan.api.accept_invitation",
	"gameplan.email_digest.open_digest_preferences",
	"gameplan.www.g.get_context_for_dev",
	"gameplan.public_access.realtime_has_permission",
	"gameplan.public_payload.can_view_presence",
}


class TestAnonymousAccessSurface(GameplanTestCase):
	def test_is_anonymous_public_switch_and_home_page_routing(self):
		self.assertTrue(gameplan.is_anonymous(ANONYMOUS))
		self.assertFalse(gameplan.is_guest(ANONYMOUS))
		self.assertTrue(gameplan.is_guest(self.guest.name))
		for user in (self.admin.name, self.member.name, self.guest.name, "Administrator"):
			self.assertFalse(gameplan.is_anonymous(user), user)
		with self.as_user(ANONYMOUS):
			self.assertTrue(gameplan.is_anonymous())
		with self.as_user(self.member):
			self.assertFalse(gameplan.is_anonymous())

		with patch.dict(frappe.conf):
			frappe.conf.pop(PUBLIC_ACCESS_CONFIG_KEY, None)
			self.assertFalse(public_access_enabled())
		for conf, expected in (
			({PUBLIC_ACCESS_CONFIG_KEY: 1}, True),
			({PUBLIC_ACCESS_CONFIG_KEY: 0}, False),
			({PUBLIC_ACCESS_CONFIG_KEY: 1, "gameplan_demo_enabled": 1}, False),
		):
			with patch.dict(frappe.conf, conf):
				self.assertEqual(public_access_enabled(), expected)
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 0}):
			self.assertIsNone(website_home_page(ANONYMOUS))

		frappe.db.set_single_value("Website Settings", "home_page", "")
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertEqual(website_home_page(ANONYMOUS), "g")
			self.assertIsNone(website_home_page(self.member.name))
		frappe.db.set_single_value("Website Settings", "home_page", "about")
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertIsNone(website_home_page(ANONYMOUS))

		frappe.db.set_single_value("Website Settings", "home_page", "")
		own = "gameplan.public_access.website_home_page"
		for hooks, expected in (
			({"get_website_user_home_page": ["frappe.utils.cstr", own]}, ANONYMOUS),
			({"get_website_user_home_page": [own], "website_user_home_page": ["portal"]}, "portal"),
			({"get_website_user_home_page": [own], "home_page": ["shop"]}, None),
		):
			with (
				patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}),
				patch("frappe.get_hooks", side_effect=lambda hook, *a, h=hooks, **kw: h.get(hook, [])),
			):
				self.assertEqual(website_home_page(ANONYMOUS), expected)

	def test_guest_role_permissions_reachable_endpoints_and_rate_limits(self):
		doctypes = frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
		self.assertTrue(doctypes)
		for doctype in doctypes:
			for perm in frappe.get_meta(doctype).permissions:
				if perm.role == ANONYMOUS:
					self.assertIn(doctype, ANONYMOUS_READABLE_DOCTYPES)
					self.assertLessEqual(
						{right for right in DOCPERM_RIGHTS if perm.get(right)}, ANONYMOUS_RIGHTS
					)
		for doctype in ANONYMOUS_READABLE_DOCTYPES:
			self.assertIn(doctype, frappe.get_hooks("permission_query_conditions", {}))
			self.assertIn(doctype, frappe.get_hooks("has_permission", {}))
			self.assertTrue(any(p.role == ANONYMOUS and p.read for p in frappe.get_meta(doctype).permissions))

		reachable = {
			path for path, ep in discover_whitelisted_endpoints().items() if ep in frappe.guest_methods
		}
		self.assertEqual(reachable, set(GUEST_REACHABLE_ENDPOINTS))
		reads = (
			set(GUEST_REACHABLE_ENDPOINTS)
			- NOT_RATE_LIMITED
			- {"gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions"}
		)
		self.assertLessEqual(reads, set(ANONYMOUS_RATE_LIMITS))
		self.assertLessEqual(set(ANONYMOUS_RATE_LIMITS) - {"document"}, set(GUEST_REACHABLE_ENDPOINTS))
		self.assertIn(
			"gameplan.public_access.limit_anonymous_request_rate", frappe.get_hooks("before_request")
		)

		ip = next(_ips)

		def req(path, *, user=ANONYMOUS, req_ip=ip, method="GET"):
			with self.as_request(path, method=method, user=user, request_ip=req_ip):
				limit_anonymous_request_rate()

		with patch.dict(
			ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 2, "gameplan.public_lists.comments": 2}
		):
			for _ in range(2):
				req("/api/method/gameplan.api.public_file")
			with self.assertRaises(frappe.RateLimitExceededError):
				req("/api/v2/method/gameplan.api.public_file")
			req("/api/method/gameplan.api.public_file", req_ip=next(_ips))
			req("/api/v2/method/gameplan.public_lists.comments")
		with patch.dict(ANONYMOUS_RATE_LIMITS, {"document": 1}):
			req("/api/v2/document/GP Discussion/1")
			for path in (
				"/api/v2/document/GP Comment/1",
				"/api/v2/document/GP Discussion/1/method/thread_reactions",
			):
				with self.assertRaises(frappe.RateLimitExceededError):
					req(path)
		with patch.dict(ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 1}):
			for _ in range(5):
				req("/api/method/gameplan.api.public_file", user=self.member.name)
		with patch.dict(ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 0}):
			for _ in range(5):
				req("/api/method/login", method="POST")
				req("/g/community/x/space/1/discussions")

	def test_default_content_hiding_robots_txt_and_public_access_audit(self):
		community = create_community(
			"Default Community", visibility=VISIBILITY_GENERAL, members=[self.member]
		)
		general = create_space("Default Space", community, members=[self.member])
		discussion = create_discussion("Default Discussion", general, owner=self.member)
		content = (
			community,
			general,
			discussion,
			create_comment(discussion, owner=self.member),
			create_poll("Default Poll", discussion, owner=self.member),
		)
		for switch_on in (0, 1):
			with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: switch_on}):
				for doc in content:
					self.assert_not_allowed(doc, "read", ANONYMOUS)
				with self.as_user(ANONYMOUS):
					for doc in content:
						self.assertNotIn(
							doc.name, frappe.get_list(doc.doctype, pluck="name", limit_page_length=0)
						)
						listed = get_client_list(doctype=doc.doctype, fields=["name"], limit=0)
						self.assertNotIn(str(doc.name), {str(r.name) for r in listed})
					self.assertNotIn(discussion.name, [r.name for r in get_discussions(limit=50)])
		with self.as_user(ANONYMOUS), switched():
			frappe.is_whitelisted(api.search_sqlite)
			self.assertEqual(api.search_sqlite("Default Discussion")["results"], [])
			with self.assertRaises(frappe.PermissionError):
				frappe.is_whitelisted(command_palette.search_sqlite)

		public_space = create_space("Hardening Public", community, visibility=VISIBILITY_PUBLIC)
		create_discussion("Hardening Discussion", public_space)
		allow = f"Allow: /g/community/{community.name}/space/{public_space.name}/"
		with switched():
			lines = gameplan_robots_rules().splitlines()
			report = public_access_audit()
		self.assertIn(allow, lines)
		self.assertFalse(any(f"/space/{general.name}/" in line for line in lines))
		self.assertEqual(lines[-1], "Disallow: /g/")
		self.assertLess(lines.index(allow), lines.index("Disallow: /g/"))
		with switched(False):
			self.assertNotIn("Allow:", gameplan_robots_rules())
		with patch.object(frappe.db, "get_single_value", return_value="User-agent: *\nDisallow: /private/"):
			robots_txt = robots_context(frappe._dict())["robots_txt"]
		self.assertTrue(robots_txt.startswith("User-agent: *\nDisallow: /private/"))
		self.assertIn("Disallow: /g/", robots_txt)

		spaces = {space.name: space for space in report.spaces}
		self.assertEqual(spaces[public_space.name].public_discussions, 1)
		self.assertEqual(spaces[general.name].public_discussions, 0)
		self.assertEqual(spaces[public_space.name].visibility_set_by, "Administrator")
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
		frappe.db.set_value("GP Project", general.name, "is_anonymous_readable", 1)
		self.assertTrue(any(str(general.name) in p for p in public_access_audit().problems))
		frappe.db.set_value("GP Project", general.name, "is_anonymous_readable", 0)

		public_space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with switched():
			self.assertNotIn(allow, gameplan_robots_rules())
