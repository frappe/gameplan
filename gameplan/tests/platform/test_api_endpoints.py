# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Contracts and access guards for Gameplan's cross-cutting API endpoints."""

import importlib
import inspect
import json
import pkgutil
from unittest.mock import patch

import frappe
from frappe.search.sqlite_search import index_docs_in_queue
from frappe.utils import add_days, now

import gameplan
from gameplan.api import (
	CLIENT_ERROR_FIELD_LIMIT,
	CLIENT_ERROR_QUOTA,
	can_access_gameplan,
	get_search_author_counts,
	get_search_filter_options,
	get_user_info,
	invite_by_email,
	log_client_error,
	onboarding,
	search_sqlite,
)
from gameplan.permissions import can_view_space
from gameplan.search_sqlite import GameplanSearch
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_member,
	create_space,
	create_user,
	declared_http_methods,
)
from gameplan.tests.search_isolation import IsolatedSearchIndex
from gameplan.ui_test_helpers import PERSONAS, _reset_personas, create_invitation, rebuild_search_index, reset
from gameplan.visibility import (
	VISIBILITY_ANONYMOUS,
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
)

EMPTY_FILTER_OPTIONS = {
	"authors": {},
	"projects": {},
	"teams": {},
	"doctypes": {},
	"tags": {},
}


class APIEndpointTestCase(GameplanTestCase):
	def assert_anonymous_denied(self, endpoint):
		"""Assert the public Frappe boundary rejects an unauthenticated caller."""
		with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
			frappe.is_whitelisted(endpoint)


class TestUITestHelperHTTPMethods(GameplanTestCase):
	def test_ui_test_mutations_are_post_only(self):
		for endpoint in (reset, rebuild_search_index, create_invitation):
			self.assertEqual(declared_http_methods(endpoint), {"POST"})


class TestWhitelistedMethodsAreTyped(GameplanTestCase):
	def test_every_argument_is_annotated(self):
		# hooks.py sets require_type_annotated_api_methods, so an unannotated argument
		# fails every call to its method. Import every module so each method is registered.
		for module in pkgutil.walk_packages(gameplan.__path__, "gameplan."):
			if ".tests" not in module.name and ".patches" not in module.name:
				importlib.import_module(module.name)

		untyped = [
			f"{fn.__module__}.{fn.__qualname__}({name})"
			for fn in frappe.whitelisted
			if fn.__module__.startswith("gameplan.")
			for name, param in inspect.signature(fn).parameters.items()
			if name not in ("self", "cls")
			and param.kind not in (param.VAR_POSITIONAL, param.VAR_KEYWORD)
			and param.annotation is param.empty
		]
		self.assertEqual(untyped, [])


# Saved before any test patches it, so a test can check the real new-site rule.
REAL_IS_NEW_SITE = gameplan.is_new_site


class TestUITestPersonas(GameplanTestCase):
	def test_reset_removes_roles_retained_from_an_earlier_scenario(self):
		guest = frappe.get_doc("User", self.guest.name)
		guest.append_roles("Gameplan Admin", "Gameplan Member")
		guest.save(ignore_permissions=True)
		member = frappe.get_doc("User", self.member.name)
		member.append_roles("Gameplan Guest")
		member.save(ignore_permissions=True)

		# Test role restoration without deleting unrelated users in the test suite.
		with patch("gameplan.ui_test_helpers.frappe.delete_doc"):
			_reset_personas()

		for email, _, role in PERSONAS:
			with self.subTest(user=email):
				user = frappe.get_doc("User", email)
				self.assertEqual([row.role for row in user.roles], [role])


class TestOnboardingEndpoint(APIEndpointTestCase):
	def setUp(self):
		super().setUp()
		# Onboarding runs only on a brand-new site. Treat the test site as new instead of
		# deleting its spaces and communities: creating a user commits, which would make
		# that deletion permanent.
		patcher = patch("gameplan.is_new_site", return_value=True)
		self.is_new_site = patcher.start()
		self.addCleanup(patcher.stop)

	def test_onboarding_uses_visibility_through_rpc_argument_matching(self):
		for visibility in (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS):
			with self.subTest(visibility=visibility), self.as_user(self.member):
				result = frappe.call(
					onboarding,
					community=f"Onboarding {visibility}",
					space="First Space",
					icon="lucide-users",
					emails="[]",
					visibility=visibility,
				)
				self.assertEqual(frappe.db.get_value("GP Project", result["space"], "visibility"), visibility)

	def test_legacy_positional_private_request_is_rejected(self):
		with self.as_user(self.member), self.assertRaises(TypeError):
			onboarding("Legacy Positional Community", "Private Space", "lucide-lock", "[]", 1)
		self.assertFalse(frappe.db.exists("GP Team", {"title": "Legacy Positional Community"}))

	def test_legacy_http_privacy_is_rejected_before_rpc_can_silently_ignore_it(self):
		for legacy in (0, 1, "1", "invalid"):
			with (
				self.subTest(legacy=legacy),
				self.as_request(
					"/api/method/gameplan.api.onboarding",
					user=self.member.name,
					method="POST",
				),
				patch.dict(frappe.form_dict, is_private=legacy),
				self.assertRaises(frappe.ValidationError),
			):
				frappe.call(
					onboarding,
					community="Rejected Legacy Community",
					space="Space",
					icon="lucide-lock",
					emails="[]",
					**frappe.form_dict,
				)
		self.assertFalse(frappe.db.exists("GP Team", {"title": "Rejected Legacy Community"}))

	def test_returns_the_created_community_and_space_route_identifiers(self):
		with self.as_user(self.member):
			result = onboarding(
				community="API Onboarding Community",
				space="API Onboarding Space",
				icon="lucide-users",
				emails="[]",
				visibility=VISIBILITY_MEMBER_ACCESS,
			)

		self.assertEqual(set(result), {"team", "space"})

		community = frappe.get_doc("GP Team", result["team"])
		space = frappe.get_doc("GP Project", result["space"])
		self.assertEqual(community.title, "API Onboarding Community")
		self.assertIsNotNone(community.get_member(self.member.name))
		self.assertEqual(space.title, "API Onboarding Space")
		self.assertEqual(space.team, community.name)
		self.assertEqual(space.icon, "lucide-users")
		self.assertEqual(space.visibility, VISIBILITY_MEMBER_ACCESS)

	def test_the_first_space_defaults_to_general_not_anonymous(self):
		"""Signup omits visibility, and the default decides whether a brand-new
		community's first space is visible to the teammates invited alongside it."""
		with self.as_user(self.member):
			result = onboarding(
				community="API Default Privacy Community",
				space="API Default Privacy Space",
				icon="lucide-users",
				emails="[]",
			)

		self.assertEqual(frappe.db.get_value("GP Project", result["space"], "visibility"), VISIBILITY_GENERAL)
		with patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0):
			self.assertFalse(can_view_space("Guest", result["space"]))

	def test_signup_cannot_publish_its_first_space(self):
		# Only a Gameplan Admin publishes. Someone signing up is not one yet.
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			frappe.call(
				onboarding,
				community="API Anonymous Onboarding Community",
				space="API Anonymous Onboarding Space",
				icon="lucide-users",
				emails="[]",
				visibility=VISIBILITY_ANONYMOUS,
			)

		self.assertFalse(frappe.db.exists("GP Team", {"title": "API Anonymous Onboarding Community"}))

	def test_runs_only_on_a_new_site(self):
		create_community("Existing Community")
		self.is_new_site.side_effect = REAL_IS_NEW_SITE

		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			onboarding(
				community="Second Onboarding Community",
				space="Second Onboarding Space",
				icon="lucide-users",
				emails='["late-invitee@example.com"]',
			)

		self.assertFalse(frappe.db.exists("GP Team", {"title": "Second Onboarding Community"}))
		self.assertFalse(frappe.db.exists("GP Invitation", {"email": "late-invitee@example.com"}))

	def test_anonymous_caller_is_denied(self):
		self.assert_anonymous_denied(onboarding)

	def test_authenticated_user_without_a_gameplan_role_is_denied(self):
		roleless_user = create_user("api-onboarding-roleless@example.com", "Roleless")

		with (
			self.as_user(roleless_user),
			self.assertRaises(frappe.PermissionError),
		):
			onboarding(
				community="Forbidden API Community",
				space="Forbidden API Space",
				icon="users",
				emails="[]",
			)

		self.assertFalse(frappe.db.exists("GP Team", {"title": "Forbidden API Community"}))


class TestSearchFilterOptionsEndpoint(IsolatedSearchIndex, APIEndpointTestCase):
	INDEX_NAME = "test_gameplan_search_filter_options.db"

	def setUp(self):
		super().setUp()
		# Must happen before the first indexable document: the doc_event hook builds a
		# fresh GameplanSearch, which resolves db_path from INDEX_NAME at construction.
		self.isolate_search_index()
		self.search = GameplanSearch()
		self.search.drop_index()

	def test_filter_options_use_an_isolated_database(self):
		self.assert_uses_isolated_index(self.search)

	def test_returns_a_stable_empty_contract_without_an_index(self):
		with self.as_user(self.member):
			result = get_search_filter_options()

		self.assertEqual(result, EMPTY_FILTER_OPTIONS)

	def test_returns_only_options_from_spaces_the_user_can_access(self):
		visible_user = create_user(
			"api-filter-visible@example.com", "Visible Filter Author", "Gameplan Member"
		)
		hidden_user = create_user("api-filter-hidden@example.com", "Hidden Filter Author", "Gameplan Member")
		visible_community = create_community(
			"API Visible Filter Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[visible_user]
		)
		hidden_community = create_community(
			"API Hidden Filter Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[hidden_user]
		)
		visible_space = create_space(
			"API Visible Filter Space",
			visible_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[visible_user],
		)
		hidden_space = create_space(
			"API Hidden Filter Space",
			hidden_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[hidden_user],
		)
		visible_tag = "api-visible-filter-tag"
		hidden_tag = "api-hidden-filter-tag"
		create_discussion(
			"Visible filter result",
			visible_space,
			content=f'<p><span class="tag-item" data-tag-label="{visible_tag}">#{visible_tag}</span></p>',
			owner=visible_user,
		)
		create_discussion(
			"Hidden filter result",
			hidden_space,
			content=f'<p><span class="tag-item" data-tag-label="{hidden_tag}">#{hidden_tag}</span></p>',
			owner=hidden_user,
		)
		self.search.build_index()

		with self.as_user(visible_user):
			result = get_search_filter_options()

		self.assertEqual(set(result), set(EMPTY_FILTER_OPTIONS))
		project_counts = {str(project): count for project, count in result["projects"].items()}
		self.assertEqual(result["authors"][visible_user.name], 1)
		self.assertEqual(project_counts[str(visible_space.name)], 1)
		self.assertEqual(result["teams"][visible_community.name], 1)
		self.assertGreaterEqual(result["doctypes"]["GP Discussion"], 1)
		self.assertEqual(result["tags"][visible_tag], 1)
		self.assertNotIn(hidden_user.name, result["authors"])
		self.assertNotIn(str(hidden_space.name), project_counts)
		self.assertNotIn(hidden_community.name, result["teams"])
		self.assertNotIn(hidden_tag, result["tags"])

	def test_lists_the_most_active_authors_and_counts_anyone_else_on_request(self):
		busy = create_user("api-filter-busy@example.com", "Busy Author", "Gameplan Member")
		quiet = create_user("api-filter-quiet@example.com", "Quiet Author", "Gameplan Member")
		outsider = create_user("api-filter-outsider@example.com", "Outsider Author", "Gameplan Member")
		community = create_community(
			"API Author Filter Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[busy, quiet]
		)
		space = create_space(
			"API Author Filter Space", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[busy, quiet]
		)
		hidden_community = create_community(
			"API Author Hidden Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[outsider]
		)
		hidden_space = create_space(
			"API Author Hidden Space",
			hidden_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[outsider],
		)
		create_discussion("Busy one", space, owner=busy)
		create_discussion("Busy two", space, owner=busy)
		create_discussion("Quiet one", space, owner=quiet)
		create_discussion("Hidden one", hidden_space, owner=outsider)
		self.search.build_index()

		with self.as_user(busy), patch("gameplan.search_sqlite.AUTHOR_OPTION_LIMIT", 1):
			options = get_search_filter_options()
			counts = get_search_author_counts(json.dumps([busy.name, quiet.name, outsider.name]))

		self.assertEqual(len(options["authors"]), 1)
		self.assertEqual(counts, {busy.name: 2, quiet.name: 1})

	def test_counts_follow_the_index_when_it_changes(self):
		community = create_community(
			"API Cached Filter Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		space = create_space(
			"API Cached Filter Space", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		create_discussion("First cached", space, owner=self.member)
		self.search.build_index()

		def count():
			with self.as_user(self.member):
				return get_search_author_counts(json.dumps([self.member.name]))[self.member.name]

		before = count()
		discussion = create_discussion("Second cached", space, owner=self.member)
		index_docs_in_queue()
		self.assertEqual(count(), before + 1)

		self.search.remove_doc("GP Discussion", discussion.name)
		self.assertEqual(count(), before)

	def test_author_counts_refuse_more_than_a_batch(self):
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			get_search_author_counts(json.dumps([f"user{i}@example.com" for i in range(101)]))

	def test_anonymous_caller_is_denied(self):
		with self.as_user("Guest"), patch.dict(frappe.conf, gameplan_public_access_enabled=0):
			with self.assertRaises(frappe.PermissionError):
				get_search_filter_options()


class TestCanAccessGameplan(APIEndpointTestCase):
	def test_administrator_can_access_without_a_gameplan_role(self):
		with self.as_user("Administrator"):
			result = can_access_gameplan()

		self.assertIs(result, True)

	def test_each_allowed_role_can_access(self):
		system_manager = create_user("api-system-manager@example.com", "System Manager", "System Manager")

		for user in (system_manager, self.admin, self.member, self.guest):
			with self.subTest(user=user.name), self.as_user(user):
				self.assertIs(can_access_gameplan(), True)

	def test_anonymous_caller_cannot_access(self):
		with self.as_user("Guest"):
			result = can_access_gameplan()

		self.assertIs(result, False)

	def test_user_without_an_allowed_role_cannot_access(self):
		roleless_user = create_user("api-roleless@example.com", "Roleless")

		with self.as_user(roleless_user):
			result = can_access_gameplan()

		self.assertIs(result, False)

	def test_user_cannot_access_when_the_gameplan_module_is_blocked(self):
		user = frappe.get_doc("User", self.member.name)
		self.addCleanup(frappe.clear_document_cache, "User", user.name)
		user.append("block_modules", {"module": "Gameplan"})
		user.save(ignore_permissions=True)
		frappe.clear_document_cache("User", user.name)

		with self.as_user(user):
			result = can_access_gameplan()

		self.assertIs(result, False)


class TestGetUserInfoEndpoint(APIEndpointTestCase):
	"""The member directory the SPA boots from: who exists, who "I" am, and how active.

	The email-visibility split (guests never see other members' addresses) lives in
	`test_members.py`; this class owns the shape of a row.
	"""

	def user_info(self, caller, target):
		with self.as_user(caller):
			rows = get_user_info(target.name)
		self.assertEqual([row.name for row in rows], [target.name])
		return rows[0]

	def test_an_anonymous_caller_reaches_the_endpoint_and_is_told_to_authenticate(self):
		"""Deliberately guest-reachable: the SPA needs the 401 that AuthenticationError
		produces to send the visitor to log in. Closing the whitelist to guests would
		return 403 instead, which the frontend treats as "logged in, but forbidden"."""
		with self.as_user("Guest"):
			frappe.is_whitelisted(get_user_info)

			with self.assertRaises(frappe.AuthenticationError):
				get_user_info()

	def test_reports_the_session_user_and_their_highest_gameplan_role(self):
		info = self.user_info(self.member, self.member)

		self.assertIs(info.session_user, True)
		self.assertEqual(info.role, "Gameplan Member")

	def test_another_member_is_not_reported_as_the_session_user(self):
		info = self.user_info(self.member, self.second_member)

		self.assertNotIn("session_user", info)
		self.assertEqual(info.role, "Gameplan Member")

	def test_a_user_holding_two_gameplan_roles_appears_once_at_the_higher_role(self):
		"""The role filter joins Has Role, so a member later promoted to admin matches
		twice; without deduplication the directory lists them twice."""
		promoted = create_member("api-promoted@example.com", "Promoted Member")
		promoted.add_roles("Gameplan Admin")

		with self.as_user(self.member):
			rows = get_user_info(users=[promoted.name])

		matches = [row for row in rows if row.name == promoted.name]
		self.assertEqual(len(matches), 1)
		self.assertEqual(matches[0].role, "Gameplan Admin")

	def test_an_empty_profile_image_leaves_the_users_own_avatar_alone(self):
		"""Nothing copies User.user_image into GP User Profile.image, so an account that
		only ever set an avatar in Frappe has one and not the other. Overwriting
		unconditionally blanked those users in the app while email digests still drew
		them, so the two renderers disagreed about the same person."""
		framework_avatar = create_member("api-avatar-framework@example.com", "Framework Avatar")
		frappe.db.set_value("User", framework_avatar.name, "user_image", "/files/framework-avatar.png")
		profile = frappe.db.get_value("GP User Profile", {"user": framework_avatar.name})
		frappe.db.set_value("GP User Profile", profile, "image", "")

		info = self.user_info(self.member, framework_avatar)

		self.assertEqual(info.user_image, "/files/framework-avatar.png")

	def test_the_profile_image_wins_when_both_are_set(self):
		"""The profile image is the one Gameplan lets you edit, so the fallback must not
		invert into "whatever Frappe holds beats what the user just uploaded"."""
		both = create_member("api-avatar-both@example.com", "Both Avatars")
		frappe.db.set_value("User", both.name, "user_image", "/files/stale-avatar.png")
		profile = frappe.db.get_value("GP User Profile", {"user": both.name})
		frappe.db.set_value("GP User Profile", profile, "image", "/files/profile-avatar.png")

		info = self.user_info(self.member, both)

		self.assertEqual(info.user_image, "/files/profile-avatar.png")

	def test_counts_the_authors_own_discussions_and_comments(self):
		author = create_member("api-counts-author@example.com", "Counts Author")
		space = create_space("API Counts Space", create_community("API Counts Community"))
		discussion = create_discussion("Counted discussion", space, owner=author)
		create_comment(discussion, owner=author)

		info = self.user_info(self.member, author)

		self.assertEqual(info.discussions_count_3m, 1)
		self.assertEqual(info.comments_count_3m, 1)

	def test_a_user_with_no_activity_counts_zero(self):
		quiet = create_member("api-counts-quiet@example.com", "Quiet Member")

		info = self.user_info(self.member, quiet)

		self.assertEqual(info.discussions_count_3m, 0)
		self.assertEqual(info.comments_count_3m, 0)

	def test_activity_older_than_three_months_is_left_out(self):
		"""The two counts are labelled "3m" in the profile; widening the window silently
		would restate a dormant account as an active one."""
		author = create_member("api-counts-stale@example.com", "Stale Author")
		space = create_space("API Stale Space", create_community("API Stale Community"))
		discussion = create_discussion("Stale discussion", space, owner=author)
		comment = create_comment(discussion, owner=author)
		# 100 days is outside a 3-month window but inside a 4-month one, so an off-by-one
		# on the window boundary changes both counts.
		long_ago = add_days(now(), -100)
		frappe.db.set_value("GP Discussion", discussion.name, "creation", long_ago, update_modified=False)
		frappe.db.set_value("GP Comment", comment.name, "creation", long_ago, update_modified=False)

		info = self.user_info(self.member, author)

		self.assertEqual(info.discussions_count_3m, 0)
		self.assertEqual(info.comments_count_3m, 0)


class TestInviteByEmailEndpoint(APIEndpointTestCase):
	"""The admin gate and role allowlist are covered in `test_members.py`, and the
	de-duplication rules in `test_invitations.py`; what is left — and what nothing else
	asserts — is that an authorized invite actually creates the invitations."""

	def setUp(self):
		super().setUp()
		# GP Invitation.after_insert emails the invitee; a bare dev site has no outgoing
		# account and raises, so mute the send for the whole case.
		sendmail = patch("frappe.sendmail")
		sendmail.start()
		self.addCleanup(sendmail.stop)

	def test_an_admin_invite_creates_an_invitation_per_address(self):
		emails = ["api-invitee-one@example.com", "api-invitee-two@example.com"]

		with self.as_user(self.admin):
			invite_by_email(", ".join(emails), role="Gameplan Member")

		for email in emails:
			with self.subTest(email=email):
				self.assertTrue(
					frappe.db.exists("GP Invitation", {"email": email, "role": "Gameplan Member"})
				)

	def test_an_unparseable_address_is_dropped_instead_of_failing_the_whole_invite(self):
		"""Admins paste address lists; one typo must not discard the other invites."""
		with self.as_user(self.admin):
			invite_by_email("api-invitee-valid@example.com, not-an-email", role="Gameplan Member")

		self.assertTrue(frappe.db.exists("GP Invitation", {"email": "api-invitee-valid@example.com"}))
		self.assertFalse(frappe.db.exists("GP Invitation", {"email": "not-an-email"}))


class TestSearchEndpoint(IsolatedSearchIndex, APIEndpointTestCase):
	INDEX_NAME = "test_gameplan_search_api_endpoint.db"

	def setUp(self):
		super().setUp()
		# Must happen before the first indexable document: the doc_event hook builds a
		# fresh GameplanSearch, which resolves db_path from INDEX_NAME at construction.
		self.isolate_search_index()
		self.search = GameplanSearch()
		self.search.drop_index()

	def test_filters_are_accepted_as_json_and_as_an_already_parsed_object(self):
		"""Both call shapes are real: a query-string caller sends the filters as a JSON
		string, while a JSON request body arrives already parsed as a dict."""
		community = create_community("API Search Community")
		space = create_space("API Search Space", community)
		create_discussion("Search endpoint coverage", space, content="apisearchneedle", owner=self.member)
		self.search.build_index()
		filters = {"project": [str(space.name)]}

		with self.as_user(self.member):
			from_object = search_sqlite("apisearchneedle", filters=filters)
			from_json = search_sqlite("apisearchneedle", filters=json.dumps(filters))

		self.assertTrue(from_object["results"])
		self.assertEqual(
			[result["id"] for result in from_object["results"]],
			[result["id"] for result in from_json["results"]],
		)

	def test_anonymous_caller_is_denied(self):
		with self.as_user("Guest"), patch.dict(frappe.conf, gameplan_public_access_enabled=0):
			with self.assertRaises(frappe.PermissionError):
				search_sqlite("apisearchneedle")


class TestLogClientErrorEndpoint(APIEndpointTestCase):
	"""The sink the frontend reports caught errors to, so a swallowed failure is traceable."""

	LOG_FILTER = {"method": ["like", "Gameplan client error%"]}

	def setUp(self):
		super().setUp()
		# Error logs can live outside the site's transaction. Delete only what a test wrote.
		self.existing_logs = {row.name for row in self.read_error_logs()}
		self.addCleanup(self.delete_logged_errors)
		self.addCleanup(self.clear_quota)
		self.clear_quota()

	def clear_quota(self):
		for user in (self.member.name, self.second_member.name):
			frappe.cache().delete_value(f"gameplan:client-error-count:{user}")

	def delete_logged_errors(self):
		for log in self.client_error_logs():
			frappe.delete_doc("Error Log", log.name, ignore_permissions=True)

	def client_error_logs(self):
		rows = self.read_error_logs()
		return [row for row in rows if row.name not in self.existing_logs]

	def read_error_logs(self):
		# The two-user test creates quota + 1 rows; virtual DocTypes default to a 20-row page.
		return frappe.get_all(
			"Error Log",
			filters=self.LOG_FILTER,
			fields=["name", "method", "error"],
			order_by="creation desc",
			limit_page_length=CLIENT_ERROR_QUOTA + 1,
		)

	def test_a_reported_error_lands_in_the_error_log_with_its_action_and_context(self):
		with self.as_user(self.member):
			log_client_error(
				message="TypeError: cannot read name\n  at publish()",
				context={"action": "publish-discussion", "draft": "draft-1"},
			)

		logs = self.client_error_logs()
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].method, "Gameplan client error: publish-discussion")
		self.assertIn("cannot read name", logs[0].error)
		self.assertIn("draft-1", logs[0].error)

	def test_a_report_without_context_still_logs(self):
		with self.as_user(self.member):
			log_client_error(message="Boom")

		logs = self.client_error_logs()
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].method, "Gameplan client error")

	def test_a_multiline_action_cannot_turn_the_title_into_a_traceback(self):
		with self.as_user(self.member):
			log_client_error(message="Boom", context={"action": "publish\nfake traceback"})

		logs = self.client_error_logs()
		self.assertEqual(logs[0].method, "Gameplan client error: publish fake traceback")
		self.assertIn("Boom", logs[0].error)

	def test_an_oversized_message_is_truncated(self):
		with self.as_user(self.member):
			log_client_error(message="x" * (CLIENT_ERROR_FIELD_LIMIT * 2))

		error = self.client_error_logs()[0].error
		self.assertIn("(truncated)", error)
		self.assertLess(len(error), CLIENT_ERROR_FIELD_LIMIT * 2)

	def test_a_looping_client_cannot_fill_the_error_log(self):
		with self.as_user(self.member):
			for _index in range(CLIENT_ERROR_QUOTA + 5):
				log_client_error(message="Boom")

		self.assertEqual(len(self.client_error_logs()), CLIENT_ERROR_QUOTA)

	def test_the_quota_is_per_user(self):
		with self.as_user(self.member):
			for _index in range(CLIENT_ERROR_QUOTA):
				log_client_error(message="Boom")
		with self.as_user(self.second_member):
			log_client_error(message="Boom from another user")

		self.assertEqual(len(self.client_error_logs()), CLIENT_ERROR_QUOTA + 1)

	def test_the_endpoint_is_post_only(self):
		self.assertEqual(declared_http_methods(log_client_error), {"POST"})

	def test_anonymous_caller_is_denied(self):
		self.assert_anonymous_denied(log_client_error)
