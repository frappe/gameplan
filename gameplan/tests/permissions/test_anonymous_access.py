# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Logged-out visitors are not signed-in Gameplan Guests; pin roles, endpoints, and default hiding."""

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
ANONYMOUS_READABLE_DOCTYPES = frozenset({"GP Team", "GP Project", "GP Discussion", "GP Comment", "GP Poll"})
ANONYMOUS_RIGHTS = frozenset({"read", "select"})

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
	"gameplan.public_payload.can_view_presence": "returns false without revealing any account data",
	"gameplan.api.public_file": "one private File, if attached to something the caller may read",
	"gameplan.public_lists.communities": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.spaces": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.comments": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.public_lists.polls": "the public view's lists; extends.client.get_list, cleaned",
	"gameplan.share_cards.image": "share image of one public discussion; nothing else is rendered",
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
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			self.assertTrue(public_access_enabled())
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 0}):
			self.assertFalse(public_access_enabled())
			self.assertIsNone(website_home_page(ANONYMOUS))
		with patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1, "gameplan_demo_enabled": 1}):
			self.assertFalse(public_access_enabled())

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

	def test_guest_role_permissions_and_reachable_endpoints_match_allowlists(self):
		doctypes = frappe.get_all("DocType", filters={"module": "Gameplan"}, pluck="name")
		self.assertTrue(doctypes)
		for doctype in doctypes:
			for perm in frappe.get_meta(doctype).permissions:
				if perm.role != ANONYMOUS:
					continue
				self.assertIn(doctype, ANONYMOUS_READABLE_DOCTYPES)
				granted = {right for right in DOCPERM_RIGHTS if perm.get(right)}
				self.assertLessEqual(granted, ANONYMOUS_RIGHTS, f"{doctype}: {sorted(granted)}")
		query_conditions = frappe.get_hooks("permission_query_conditions", {})
		has_permission = frappe.get_hooks("has_permission", {})
		for doctype in ANONYMOUS_READABLE_DOCTYPES:
			self.assertIn(doctype, query_conditions)
			self.assertIn(doctype, has_permission)
			self.assertTrue(any(p.role == ANONYMOUS and p.read for p in frappe.get_meta(doctype).permissions))

		reachable = {
			path
			for path, endpoint in discover_whitelisted_endpoints().items()
			if endpoint in frappe.guest_methods
		}
		self.assertEqual(reachable, set(GUEST_REACHABLE_ENDPOINTS))

	def test_default_content_stays_invisible_and_command_palette_stays_closed(self):
		community = create_community("Default Community", members=[self.member])
		space = create_space("Default Space", community, members=[self.member])
		discussion = create_discussion("Default Discussion", space, owner=self.member)
		comment = create_comment(discussion, owner=self.member)
		poll = create_poll("Default Poll", discussion, owner=self.member)
		content = (community, space, discussion, comment, poll)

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

		with self.as_user(ANONYMOUS), patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: 1}):
			frappe.is_whitelisted(api.search_sqlite)
			self.assertEqual(api.search_sqlite("Default Discussion")["results"], [])
			with self.assertRaises(frappe.PermissionError):
				frappe.is_whitelisted(command_palette.search_sqlite)
