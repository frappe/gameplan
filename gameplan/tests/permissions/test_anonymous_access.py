# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous access surface: roles, endpoints, rate limits, robots.txt, and pre-flight audit."""

import itertools
from unittest.mock import patch

import frappe
from frappe.permissions import rights as DOCPERM_RIGHTS

import gameplan
from gameplan import api, command_palette
from gameplan import public_access as pa
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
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
	"gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions",
	"gameplan.api.search_sqlite",
	"gameplan.api.get_search_filter_options",
	"gameplan.api.get_user_info",
	"gameplan.api.accept_invitation",
	"gameplan.email_digest.open_digest_preferences",
	"gameplan.www.g.get_context_for_dev",
	"gameplan.gameplan.doctype.gp_discussion.api.get_discussions",
	"gameplan.api.get_public_user_info",
	"gameplan.public_access.realtime_has_permission",
	"gameplan.public_payload.can_view_presence",
	"gameplan.api.public_file",
	"gameplan.public_lists.communities",
	"gameplan.public_lists.spaces",
	"gameplan.public_lists.comments",
	"gameplan.public_lists.polls",
	"gameplan.share_cards.image",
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
		self.assertTrue(
			gameplan.is_anonymous(ANONYMOUS)
			and not gameplan.is_guest(ANONYMOUS)
			and gameplan.is_guest(self.guest.name)
		)
		for user in (self.admin.name, self.member.name, self.guest.name, "Administrator"):
			self.assertFalse(gameplan.is_anonymous(user), user)
		with self.as_user(ANONYMOUS):
			self.assertTrue(gameplan.is_anonymous())
		with self.as_user(self.member):
			self.assertFalse(gameplan.is_anonymous())

		with patch.dict(frappe.conf):
			frappe.conf.pop(pa.PUBLIC_ACCESS_CONFIG_KEY, None)
			self.assertFalse(pa.public_access_enabled())
		for conf, expected in (
			({pa.PUBLIC_ACCESS_CONFIG_KEY: 1}, True),
			({pa.PUBLIC_ACCESS_CONFIG_KEY: 0}, False),
			({pa.PUBLIC_ACCESS_CONFIG_KEY: 1, "gameplan_demo_enabled": 1}, False),
		):
			with patch.dict(frappe.conf, conf):
				self.assertEqual(pa.public_access_enabled(), expected)
		with patch.dict(frappe.conf, {pa.PUBLIC_ACCESS_CONFIG_KEY: 0}):
			self.assertIsNone(pa.website_home_page(ANONYMOUS))

		frappe.db.set_single_value("Website Settings", "home_page", "")
		with patch.dict(frappe.conf, {pa.PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertEqual(
				(pa.website_home_page(ANONYMOUS), pa.website_home_page(self.member.name)), ("g", None)
			)
		frappe.db.set_single_value("Website Settings", "home_page", "about")
		with patch.dict(frappe.conf, {pa.PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertIsNone(pa.website_home_page(ANONYMOUS))

		frappe.db.set_single_value("Website Settings", "home_page", "")
		own = "gameplan.public_access.website_home_page"
		for hooks, expected in (
			({"get_website_user_home_page": ["frappe.utils.cstr", own]}, ANONYMOUS),
			({"get_website_user_home_page": [own], "website_user_home_page": ["portal"]}, "portal"),
			({"get_website_user_home_page": [own], "home_page": ["shop"]}, None),
		):
			with (
				patch.dict(frappe.conf, {pa.PUBLIC_ACCESS_CONFIG_KEY: 1}),
				patch("frappe.get_hooks", side_effect=lambda hook, *a, h=hooks, **kw: h.get(hook, [])),
			):
				self.assertEqual(pa.website_home_page(ANONYMOUS), expected)

	def test_guest_role_permissions_reachable_endpoints_and_rate_limits(self):
		doctypes = frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
		self.assertTrue(doctypes)
		for dt in doctypes:
			for perm in frappe.get_meta(dt).permissions:
				if perm.role == ANONYMOUS:
					self.assertIn(dt, ANONYMOUS_READABLE_DOCTYPES)
					self.assertLessEqual({r for r in DOCPERM_RIGHTS if perm.get(r)}, ANONYMOUS_RIGHTS)
		for dt in ANONYMOUS_READABLE_DOCTYPES:
			self.assertIn(dt, frappe.get_hooks("permission_query_conditions", {}))
			self.assertIn(dt, frappe.get_hooks("has_permission", {}))
			self.assertTrue(any(p.role == ANONYMOUS and p.read for p in frappe.get_meta(dt).permissions))

		reachable = {p for p, ep in discover_whitelisted_endpoints().items() if ep in frappe.guest_methods}
		self.assertEqual(reachable, GUEST_REACHABLE_ENDPOINTS)
		reads = (
			GUEST_REACHABLE_ENDPOINTS
			- NOT_RATE_LIMITED
			- {"gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions"}
		)
		self.assertLessEqual(reads, set(pa.ANONYMOUS_RATE_LIMITS))
		self.assertLessEqual(set(pa.ANONYMOUS_RATE_LIMITS) - {"document"}, GUEST_REACHABLE_ENDPOINTS)
		self.assertIn(
			"gameplan.public_access.limit_anonymous_request_rate", frappe.get_hooks("before_request")
		)

		ip = next(_ips)

		def req(path, *, user=ANONYMOUS, req_ip=ip, method="GET"):
			with self.as_request(path, method=method, user=user, request_ip=req_ip):
				pa.limit_anonymous_request_rate()

		with patch.dict(
			pa.ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 2, "gameplan.public_lists.comments": 2}
		):
			for _ in range(2):
				req("/api/method/gameplan.api.public_file")
			with self.assertRaises(frappe.RateLimitExceededError):
				req("/api/v2/method/gameplan.api.public_file")
			req("/api/method/gameplan.api.public_file", req_ip=next(_ips))
			req("/api/v2/method/gameplan.public_lists.comments")
		with patch.dict(pa.ANONYMOUS_RATE_LIMITS, {"document": 1}):
			req("/api/v2/document/GP Discussion/1")
			for path in (
				"/api/v2/document/GP Comment/1",
				"/api/v2/document/GP Discussion/1/method/thread_reactions",
			):
				with self.assertRaises(frappe.RateLimitExceededError):
					req(path)
		with patch.dict(pa.ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 1}):
			for _ in range(5):
				req("/api/method/gameplan.api.public_file", user=self.member.name)
		with patch.dict(pa.ANONYMOUS_RATE_LIMITS, {"gameplan.api.public_file": 0}):
			for _ in range(5):
				req("/api/method/login", method="POST")
				req("/g/community/x/space/1/discussions")

	def set_signup_role(self, role: str):
		"""Make `role` the only one a new signup gets, on both the old and new Frappe setting."""
		from frappe.website.doctype.website_settings import website_settings

		if not hasattr(website_settings, "get_signup_roles"):
			frappe.db.set_single_value("Portal Settings", "default_role", role)
			return
		for current in pa.signup_roles()[0]:
			website_settings.remove_signup_role(current)
		website_settings.add_signup_role(role)
		# The database rolls back after the test, but the cached settings do not.
		self.addCleanup(frappe.clear_document_cache, "Website Settings", "Website Settings")

	def test_default_content_hiding_robots_txt_and_public_access_audit(self):
		comm = fx.create_community("Default Community", visibility=VISIBILITY_GENERAL, members=[self.member])
		gen = fx.create_space("Default Space", comm, members=[self.member])
		disc = fx.create_discussion("Default Discussion", gen, owner=self.member)
		content = (
			comm,
			gen,
			disc,
			fx.create_comment(disc, owner=self.member),
			fx.create_poll("Default Poll", disc, owner=self.member),
		)
		for on in (0, 1):
			with patch.dict(frappe.conf, {pa.PUBLIC_ACCESS_CONFIG_KEY: on}):
				for doc in content:
					self.assert_not_allowed(doc, "read", ANONYMOUS)
				with self.as_user(ANONYMOUS):
					for doc in content:
						self.assertNotIn(
							doc.name, frappe.get_list(doc.doctype, pluck="name", limit_page_length=0)
						)
						self.assertNotIn(
							str(doc.name),
							{
								str(r.name)
								for r in get_client_list(doctype=doc.doctype, fields=["name"], limit=0)
							},
						)
					self.assertNotIn(disc.name, [r.name for r in get_discussions(limit=50)])
		with self.as_user(ANONYMOUS), switched():
			frappe.is_whitelisted(api.search_sqlite)
			self.assertEqual(api.search_sqlite("Default Discussion")["results"], [])
			with self.assertRaises(frappe.PermissionError):
				frappe.is_whitelisted(command_palette.search_sqlite)

		pub = fx.create_space("Hardening Public", comm, visibility=VISIBILITY_PUBLIC)
		fx.create_discussion("Hardening Discussion", pub)
		allow = f"Allow: /g/community/{comm.name}/space/{pub.name}/"
		with switched():
			lines, report = gameplan_robots_rules().splitlines(), pa.public_access_audit()
		self.assertTrue(
			allow in lines
			and lines[-1] == "Disallow: /g/"
			and lines.index(allow) < lines.index("Disallow: /g/")
		)
		self.assertFalse(any(f"/space/{gen.name}/" in line for line in lines))
		with switched(False):
			self.assertNotIn("Allow:", gameplan_robots_rules())
		with patch.object(frappe.db, "get_single_value", return_value="User-agent: *\nDisallow: /private/"):
			txt = robots_context(frappe._dict())["robots_txt"]
		self.assertTrue(txt.startswith("User-agent: *\nDisallow: /private/") and "Disallow: /g/" in txt)

		spaces = {s.name: s for s in report.spaces}
		self.assertEqual(
			(
				spaces[pub.name].public_discussions,
				spaces[gen.name].public_discussions,
				spaces[pub.name].visibility_set_by,
				report.public_access_enabled,
			),
			(1, 0, "Administrator", True),
		)
		for role in ("Gameplan Member", "Gameplan Admin", "System Manager"):
			self.set_signup_role(role)
			self.assertTrue(any(role in p for p in pa.public_access_audit().problems))
		with patch("builtins.print"), self.assertRaises(frappe.ValidationError):
			pa.audit_public_access()
		self.set_signup_role("Gameplan Guest")
		self.assertEqual(pa.public_access_audit().problems, [])
		with patch("builtins.print") as printed:
			pa.audit_public_access()
		self.assertIn("No problems found", str(printed.call_args_list[-1]))
		frappe.db.set_value("GP Project", gen.name, "is_anonymous_readable", 1)
		self.assertTrue(any(str(gen.name) in p for p in pa.public_access_audit().problems))
		frappe.db.set_value("GP Project", gen.name, "is_anonymous_readable", 0)
		pub.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with switched():
			self.assertNotIn(allow, gameplan_robots_rules())
