# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Logged-out visitors are not signed-in Gameplan Guests.

Pin their role rights, reachable endpoints, and inability to read default content.
"""

from unittest.mock import patch

import frappe
from frappe.permissions import rights as DOCPERM_RIGHTS

import gameplan
from gameplan import api, command_palette
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.public_access import PUBLIC_ACCESS_CONFIG_KEY, public_access_enabled, website_home_page
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
)
from gameplan.tests.test_get_request_transactions import discover_whitelisted_endpoints

ANONYMOUS = "Guest"

# Both document and list permissions must scope these Guest-readable doctypes.
ANONYMOUS_READABLE_DOCTYPES = frozenset({"GP Team", "GP Project", "GP Discussion", "GP Comment", "GP Poll"})
ANONYMOUS_RIGHTS = frozenset({"read", "select"})

# Every whitelisted endpoint a request with nobody signed in can reach, and why.
GUEST_REACHABLE_ENDPOINTS = {
	"gameplan.gameplan.doctype.gp_discussion.gp_discussion.GPDiscussion.thread_reactions": (
		"readable thread only; reaction totals without account identities"
	),
	"gameplan.api.search_sqlite": "public discussions and comments only, with live guards and safe metadata",
	"gameplan.api.get_search_filter_options": "public space/community facets only, without authors or counts",
	"gameplan.api.get_user_info": "throws AuthenticationError for an anonymous caller first",
	"gameplan.api.accept_invitation": "invitation email link, opened by a plain browser navigation",
	"gameplan.email_digest.open_digest_preferences": "digest email link; signs the user in",
	"gameplan.www.g.get_context_for_dev": "throws unless developer_mode",
	"gameplan.gameplan.doctype.gp_discussion.api.get_discussions": "the feed; filtered to readable spaces",
	"gameplan.api.get_public_user_info": "name and avatar of authors of public content only",
	"gameplan.public_access.realtime_has_permission": "frappe's socket permission check, minus doctype rooms",
	"gameplan.guest_payload.can_view_presence": "returns false without revealing any account data",
	"gameplan.api.public_file": "one private File, if attached to something the caller may read",
	"gameplan.public_lists.communities": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.spaces": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.comments": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.polls": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.share_cards.image": "share image of one public discussion; nothing else is rendered",
}


class TestIsAnonymous(GameplanTestCase):
	def test_only_a_request_with_nobody_signed_in_is_anonymous(self):
		self.assertTrue(gameplan.is_anonymous(ANONYMOUS))

		for user in (self.admin.name, self.member.name, self.guest.name, "Administrator"):
			self.assertFalse(gameplan.is_anonymous(user), user)

	def test_is_guest_does_not_cover_anonymous_visitors(self):
		# The gap is_anonymous() exists for: is_guest() is about a role, and a request with
		# nobody signed in holds no Gameplan role.
		self.assertFalse(gameplan.is_guest(ANONYMOUS))
		self.assertTrue(gameplan.is_guest(self.guest.name))
		self.assertFalse(gameplan.is_anonymous(self.guest.name))

	def test_it_reads_the_session_user_by_default(self):
		with self.as_user(ANONYMOUS):
			self.assertTrue(gameplan.is_anonymous())

		with self.as_user(self.member):
			self.assertFalse(gameplan.is_anonymous())


class TestPublicAccessSwitch(GameplanTestCase):
	def test_it_is_off_by_default(self):
		with patch.dict(frappe.conf):
			frappe.conf.pop(PUBLIC_ACCESS_CONFIG_KEY, None)
			self.assertFalse(public_access_enabled())

	def test_site_config_turns_it_on_and_off(self):
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertTrue(public_access_enabled())

		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 0}):
			self.assertFalse(public_access_enabled())

	def test_demo_mode_keeps_it_off(self):
		# `?demo` on a demo site signs the visitor in as a real demo user, so a public reader
		# would become a member partway through a visit.
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1, "gameplan_demo_enabled": 1}):
			self.assertFalse(public_access_enabled())


class TestSiteHomePage(GameplanTestCase):
	def test_visitors_land_in_the_app_when_public_access_is_on(self):
		frappe.db.set_single_value("Website Settings", "home_page", "")
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertEqual(website_home_page(ANONYMOUS), "g")
			self.assertIsNone(website_home_page(self.member.name))

	def test_a_home_page_set_in_website_settings_wins(self):
		frappe.db.set_single_value("Website Settings", "home_page", "about")
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertIsNone(website_home_page(ANONYMOUS))

	def test_another_apps_home_page_wins(self):
		# Frappe asks only the last app's hook, so Gameplan's hook answers for the others.
		frappe.db.set_single_value("Website Settings", "home_page", "")
		own = "gameplan.public_access.website_home_page"
		cases = (
			({"get_website_user_home_page": ["frappe.utils.cstr", own]}, ANONYMOUS),
			({"get_website_user_home_page": [own], "website_user_home_page": ["portal"]}, "portal"),
			({"get_website_user_home_page": [own], "home_page": ["shop"]}, None),
		)
		for hooks, expected in cases:
			with (
				self.subTest(hooks=hooks),
				patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}),
				patch("frappe.get_hooks", side_effect=lambda hook, *args, h=hooks, **kw: h.get(hook, [])),
			):
				self.assertEqual(website_home_page(ANONYMOUS), expected)

	def test_a_private_site_keeps_its_own_home_page(self):
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 0}):
			self.assertIsNone(website_home_page(ANONYMOUS))


class TestRoleLayer(GameplanTestCase):
	def test_no_gameplan_doctype_grants_more_to_anonymous_visitors_than_allowed(self):
		doctypes = frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
		self.assertTrue(doctypes)

		for doctype in doctypes:
			for perm in frappe.get_meta(doctype).permissions:
				if perm.role != ANONYMOUS:
					continue
				self.assertIn(
					doctype,
					ANONYMOUS_READABLE_DOCTYPES,
					f"{doctype} grants the Guest role access, which reaches people who are not signed in",
				)
				granted = {right for right in DOCPERM_RIGHTS if perm.get(right)}
				self.assertLessEqual(
					granted, ANONYMOUS_RIGHTS, f"{doctype} grants the Guest role {sorted(granted)}"
				)

	def test_every_anonymously_readable_doctype_is_scoped_for_lists_and_documents(self):
		query_conditions = frappe.get_hooks("permission_query_conditions", {})
		has_permission = frappe.get_hooks("has_permission", {})
		for doctype in ANONYMOUS_READABLE_DOCTYPES:
			with self.subTest(doctype=doctype):
				self.assertIn(doctype, query_conditions)
				self.assertIn(doctype, has_permission)
				self.assertTrue(
					any(perm.role == ANONYMOUS and perm.read for perm in frappe.get_meta(doctype).permissions)
				)


class TestGuestReachableEndpoints(GameplanTestCase):
	def test_only_the_listed_endpoints_answer_a_request_with_nobody_signed_in(self):
		reachable = {
			path
			for path, endpoint in discover_whitelisted_endpoints().items()
			if endpoint in frappe.guest_methods
		}

		self.assertEqual(reachable, set(GUEST_REACHABLE_ENDPOINTS))


class TestDefaultsStayInvisible(GameplanTestCase):
	"""Onboarding defaults must never expose existing content to anonymous visitors."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Default Community", members=[self.member])
		self.space = create_space("Default Space", self.community, members=[self.member])
		self.discussion = create_discussion("Default Discussion", self.space, owner=self.member)
		self.comment = create_comment(self.discussion, owner=self.member)
		self.poll = create_poll("Default Poll", self.discussion, owner=self.member)
		self.content = (self.community, self.space, self.discussion, self.comment, self.poll)

	def test_no_single_document_can_be_read(self):
		for switch_on in (0, 1):
			with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: switch_on}):
				for doc in self.content:
					with self.subTest(switch=switch_on, doctype=doc.doctype):
						self.assert_not_allowed(doc, "read", ANONYMOUS)

	def test_no_list_shows_them(self):
		for switch_on in (0, 1):
			with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: switch_on}), self.as_user(ANONYMOUS):
				for doc in self.content:
					with self.subTest(switch=switch_on, doctype=doc.doctype):
						self.assertNotIn(
							doc.name, frappe.get_list(doc.doctype, pluck="name", limit_page_length=0)
						)
						listed = get_client_list(doctype=doc.doctype, fields=["name"], limit=0)
						self.assertNotIn(str(doc.name), {str(row.name) for row in listed})
				with self.subTest(switch=switch_on, endpoint="get_discussions"):
					self.assertNotIn(self.discussion.name, [row.name for row in get_discussions(limit=50)])

	def test_public_search_does_not_open_the_member_command_palette(self):
		with self.as_user(ANONYMOUS), patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			frappe.is_whitelisted(api.search_sqlite)
			self.assertEqual(api.search_sqlite("Default Discussion")["results"], [])
			with self.assertRaises(frappe.PermissionError):
				frappe.is_whitelisted(command_palette.search_sqlite)
