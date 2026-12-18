# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Public payloads hide identities and member lists, including through REST and realtime."""

import json
from unittest.mock import patch

import frappe
import frappe.api.v2
from frappe.database.query import Engine
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

from gameplan import public_lists
from gameplan.api import get_public_user_info, get_user_info
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.public_payload import can_view_presence, hide_guest_identity_data
from gameplan.public_access import realtime_has_permission, refuse_generic_routes_for_anonymous
from gameplan.public_payload import (
	AUTHOR_FIELDS,
	PRIVATE_FIELDS,
	PUBLIC_CHILD_FIELDS,
	PUBLIC_FIELDS,
	STANDARD_PUBLIC_FIELDS,
	TABLE_FIELDS,
	handles_for,
	public_authors,
	replace_user_ids_in_html,
)
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	create_user,
	grant_guest_access,
)
from gameplan.tests.fixtures import public_access as switched_on
from gameplan.tests.permissions.test_anonymous_access import ANONYMOUS_READABLE_DOCTYPES
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC

ANONYMOUS = "Guest"
LAYOUT_FIELDTYPES = {"Section Break", "Column Break", "Tab Break"}
STANDARD_COLUMNS = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"}


def api_request(path, form=None):
	frappe.local.form_dict = frappe._dict(form or {})
	return Request(EnvironBuilder(path=path).get_environ())


def strings_in(value):
	if isinstance(value, str):
		yield value
	elif isinstance(value, dict):
		for key, item in value.items():
			yield str(key)
			yield from strings_in(item)
	elif isinstance(value, list | tuple):
		for item in value:
			yield from strings_in(item)


class PublicContentTestCase(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community(
			"Payload Community", visibility=VISIBILITY_GENERAL, members=[self.member, self.second_member]
		)
		self.space = create_space(
			"Payload Space", self.community, visibility=VISIBILITY_PUBLIC, members=[self.member]
		)
		self.general_space = create_space("Payload General Space", self.community)
		self.member_handle = handles_for([self.member.name])[self.member.name]
		self.second_handle = handles_for([self.second_member.name])[self.second_member.name]
		content = (
			"<p>Hi "
			f'<span data-type="mention" data-id="{self.second_member.name}" data-label="Second Member">'
			"@Second Member</span>, write to me at mira@typed.test.</p>"
			f'<blockquote data-rich-quote-id="1" data-author="{self.second_member.name}"><p>quoted</p>'
			"</blockquote>"
			'<p><span data-type="mention" data-id="nobody@elsewhere.test">@Nobody</span></p>'
		)
		self.discussion = create_discussion(
			"Payload Discussion", self.space, content=content, owner=self.member
		)
		self.comment = create_comment(self.discussion, content=content, owner=self.second_member)
		self.poll = create_poll("Payload Poll", self.discussion, owner=self.member)
		for doc in (self.discussion, self.comment, self.poll):
			for user in (self.member, self.second_member):
				with self.as_user(user):
					doc.react(operations=[{"emoji": "👍", "operation": "add"}])
		with self.as_user(self.second_member.name):
			frappe.get_doc("GP Poll", self.poll.name).submit_vote(self.poll.options[0].title)
		self.hidden_discussion = create_discussion(
			"Payload Hidden Discussion", self.general_space, owner=self.outsider
		)

	def assert_carries_no_user_ids(self, payload, label):
		for string in strings_in(payload):
			self.assertNotIn("@example.com", string, label)
			self.assertNotIn("nobody@elsewhere.test", string, label)
			self.assertNotEqual(string, "Administrator", label)


class TestPublicPayloadClassification(GameplanTestCase):
	"""Every field of every anonymously readable doctype is explicitly classified."""

	def test_classification_covers_every_field_without_exposing_user_links_or_child_identities(self):
		self.assertEqual(set(PUBLIC_FIELDS), set(ANONYMOUS_READABLE_DOCTYPES))
		for doctype in PUBLIC_FIELDS:
			meta = frappe.get_meta(doctype)
			columns = {df.fieldname for df in meta.fields if df.fieldtype not in LAYOUT_FIELDTYPES}
			columns |= STANDARD_COLUMNS
			groups = {
				"standard": STANDARD_PUBLIC_FIELDS & columns,
				"public": PUBLIC_FIELDS[doctype],
				"author": AUTHOR_FIELDS[doctype],
				"table": set(TABLE_FIELDS[doctype]),
				"private": set(PRIVATE_FIELDS[doctype]),
			}
			for fieldname in columns:
				with self.subTest(doctype=doctype, field=fieldname):
					found_in = [group for group, names in groups.items() if fieldname in names]
					self.assertEqual(
						len(found_in),
						1,
						f"{doctype}.{fieldname} must be classified in gameplan/public_payload.py exactly"
						f" once, found in {found_in or 'none'}",
					)
			for group, names in groups.items():
				with self.subTest(doctype=doctype, group=group):
					self.assertLessEqual(names, columns, f"{group} names fields {doctype} does not have")
			for df in meta.fields:
				if df.fieldtype == "Link" and df.options == "User":
					self.assertNotIn(df.fieldname, PUBLIC_FIELDS[doctype])
		for doctype, tables in TABLE_FIELDS.items():
			for table, child_doctype in tables.items():
				self.assertEqual(frappe.get_meta(doctype).get_field(table).options, child_doctype)
				child_meta = frappe.get_meta(child_doctype)
				for fieldname in PUBLIC_CHILD_FIELDS.get(child_doctype, ()):
					df = child_meta.get_field(fieldname)
					self.assertFalse(df and df.fieldtype == "Link" and df.options == "User")
					self.assertNotIn(fieldname, {"user", "owner", "modified_by"})
		self.assertNotIn("GP Member", PUBLIC_CHILD_FIELDS)
		self.assertNotIn("GP Poll Vote", PUBLIC_CHILD_FIELDS)


class TestPublicDocuments(PublicContentTestCase):
	def test_anonymous_documents_strip_emails_members_and_deleted_content_while_using_handles(self):
		public_docs = [self.community, self.space, self.discussion, self.comment, self.poll]
		with switched_on(), self.as_user(ANONYMOUS):
			for doc in public_docs:
				for label, payload in {
					"as_dict": frappe.get_doc(doc.doctype, doc.name).as_dict(),
					"as_dict(no_nulls)": frappe.get_doc(doc.doctype, doc.name).as_dict(no_nulls=True),
					"api/v2 read_doc": frappe.api.v2.read_doc(doc.doctype, doc.name),
				}.items():
					with self.subTest(doctype=doc.doctype, path=label):
						self.assert_carries_no_user_ids(payload, f"{doc.doctype} via {label}")
						self.assertNotIn("modified_by", payload)
						self.assertFalse(payload.get("members"))
			discussion = frappe.get_doc("GP Discussion", self.discussion.name).as_dict()
			comment = frappe.get_doc("GP Comment", self.comment.name).as_dict()
		self.assertEqual((discussion.owner, comment.owner), (self.member_handle, self.second_handle))
		self.assertIn(f'data-id="{self.second_handle}"', discussion.content)
		self.assertIn(f'data-author="{self.second_handle}"', discussion.content)
		self.assertIn('data-id=""', discussion.content)
		self.assertIn("mira@typed.test.", discussion.content, "text the author wrote stays")

		# HTML replacement only alters user-id attribute values, not body text or filenames.
		html = (
			'<a href="mailto:x@y.test" data-id="a@b.test" title=\'Administrator\'>a@b.test</a>'
			'<img src="/files/a@2x.png">'
		)
		self.assertEqual(
			replace_user_ids_in_html(html, {"a@b.test": "ann"}),
			'<a href="mailto:x@y.test" data-id="ann" title=\'\'>a@b.test</a><img src="/files/a@2x.png">',
		)

		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		with switched_on(), self.as_user(ANONYMOUS):
			self.assertIsNone(frappe.get_doc("GP Comment", self.comment.name).as_dict().content)

	def test_anonymous_reactions_and_votes_are_totals_only_and_gated(self):
		with switched_on(), self.as_user(ANONYMOUS):
			reactions = self.discussion.thread_reactions()
			discussion_reactions = [r for r in reactions if r.reference_doctype == "GP Discussion"]
			poll = frappe.get_doc("GP Poll", self.poll.name).as_dict()
		self.assertEqual([r.emoji for r in discussion_reactions], ["👍", "👍"])
		for reaction in reactions:
			self.assertEqual(set(reaction), {"name", "emoji", "reference_doctype", "reference_name"})
		self.assertEqual((poll.votes, poll.total_votes, sum(o.votes for o in poll.options)), ([], 1, 1))
		with self.as_user(ANONYMOUS), self.assertRaises(frappe.PermissionError):
			self.discussion.thread_reactions()
		with switched_on(), self.as_user(ANONYMOUS), self.assertRaises(frappe.PermissionError):
			self.hidden_discussion.thread_reactions()

	def test_signed_in_users_see_documents_as_before(self):
		with switched_on(), self.as_user(self.member.name):
			discussion = frappe.get_doc("GP Discussion", self.discussion.name).as_dict()
			reactions = self.discussion.thread_reactions()
			space = frappe.get_doc("GP Project", self.space.name).as_dict()
			poll = frappe.get_doc("GP Poll", self.poll.name).as_dict()
		self.assertEqual(discussion.owner, self.member.name)
		self.assertIn(f'data-id="{self.second_member.name}"', discussion.content)
		self.assertEqual({r.user for r in reactions}, {self.member.name, self.second_member.name})
		self.assertIn(self.member.name, [m.user for m in space.members])
		self.assertEqual([v.user for v in poll.votes], [self.second_member.name])
		self.assertIn("modified_by", discussion)

	def test_guest_directory_people_page_documents_and_mentions_use_handles_and_public_scope(self):
		from gameplan.gameplan.doctype.gp_user_profile.gp_user_profile import get_list as profile_list

		create_discussion("Payload Team Discussion", self.general_space, owner=self.member)
		with switched_on(), self.as_user(self.guest):
			payload = frappe.get_doc("GP Discussion", self.discussion.name).as_dict()
			reactions = self.discussion.thread_reactions()
			directory = get_user_info()
			self.assertEqual(payload.owner, self.member_handle)
			self.assertEqual({row.user for row in reactions}, {self.member_handle, self.second_handle})
			self.assertIn(f'data-id="{self.second_handle}"', payload.content)
			self.assertIn("mira@typed.test.", payload.content)
			self.assertEqual(get_user_info(self.member_handle)[0].name, self.member_handle)
			self.assertNotIn(self.member.name, frappe.as_json([payload, directory]))
			self.assertEqual(
				{row.name for row in directory}, {self.guest.name, self.member_handle, self.second_handle}
			)
			self.assertEqual(
				next(r for r in directory if r.name == self.member_handle).discussions_count_3m, 1
			)
			people = profile_list(fields=["user"], limit=100)
			people_users = {row.user for row in people}
			self.assertNotIn(self.outsider.name, people_users)
			self.assertNotIn(self.admin.name, people_users)
			self.assertEqual(next(r for r in people if r.user == self.member.name).discussions_count, 1)
			comment = frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=self.discussion.name,
				content=f'<p><span data-type="mention" data-id="{self.member_handle}">@Member</span></p>',
			).insert()
		self.assertTrue(
			frappe.db.exists(
				"GP Notification", {"comment": comment.name, "to_user": self.member.name, "type": "Mention"}
			)
		)

		grant_guest_access(self.guest, self.general_space)
		outsider_handle = handles_for([self.outsider.name])[self.outsider.name]
		with switched_on(), self.as_user(self.guest):
			self.assertIn(outsider_handle, {row.name for row in get_user_info()})

		unassigned = create_user("unassigned@example.com", "Unassigned")
		with self.as_user(unassigned), self.assertRaises(frappe.PermissionError):
			get_user_info()

	def test_guest_poll_choices_keep_answer_text_while_voter_accounts_use_handles(self):
		for answer in (self.member.name, "nobody@elsewhere.test", "Administrator"):
			with self.subTest(answer=answer):
				poll = create_poll("Email Answer Poll", self.discussion, options=(answer, "Other"))
				with self.as_user(self.member):
					poll.submit_vote(answer)
				with switched_on(), self.as_user(self.guest):
					poll.submit_vote(answer)
					payload = frappe.api.v2.read_doc("GP Poll", poll.name)
					response = Response(frappe.as_json(payload), content_type="application/json")
					hide_guest_identity_data(response, api_request(f"/api/v2/document/GP Poll/{poll.name}"))
					for result in (payload, response.get_json()):
						self.assertEqual(result["options"][0]["title"], answer)
						self.assertEqual([v["option"] for v in result["votes"]], [answer, answer])
						self.assertEqual(
							[v["user"] for v in result["votes"]], [self.member_handle, self.guest.name]
						)

	def test_guest_response_hook_cleans_gameplan_responses_only_and_fails_closed(self):
		def response_for(body, path, form=None, **kwargs):
			response = Response(frappe.as_json(body), content_type="application/json", **kwargs)
			hide_guest_identity_data(response, api_request(path, form))
			return response

		with self.as_user(self.guest):
			body = {
				"data": [{"alias": self.member.name, "user": self.guest.name}],
				"counts": {self.member.name: 2},
				"_server_messages": f'["Account {self.member.name} is unavailable"]',
				"image": f"/files/{self.member.name}.png",
				"errors": [
					{
						"type": "PermissionError",
						"exception": f"Traceback: {self.member.name}",
						"message": f"Account {self.member.name} is unavailable",
					}
				],
			}
			self.assertEqual(
				response_for(body, "/api/v2/method/gameplan.api.get_user_info").get_json(),
				{
					"data": [{"alias": self.member_handle, "user": self.guest.name}],
					"counts": {self.member_handle: 2},
					"_server_messages": f'["Account {self.member_handle} is unavailable"]',
					"image": f"/files/{self.member.name}.png",
					"errors": [
						{"type": "PermissionError", "message": f"Account {self.member_handle} is unavailable"}
					],
				},
			)
			with (
				patch("gameplan.public_payload.handles_for", side_effect=RuntimeError("lookup failed")),
				patch("frappe.log_error"),
			):
				failed = response_for(
					{"owner": self.member.name}, "/api/v2/method/gameplan.api.get_user_info"
				)
			self.assertEqual(failed.status_code, 500)
			self.assertNotIn(self.member.name, failed.get_data(as_text=True))

			raw = {"data": {"owner": self.member.name}}
			cleaned = {"data": {"owner": self.member_handle}}
			for path, *form in (
				("/api/method/gameplan.api.get_user_info",),
				(f"/api/v2/document/GP Discussion/{self.discussion.name}",),
				("/api/v2/method/GP Discussion/track_visit", {"name": self.discussion.name}),
				("/api/resource/gp comment",),
				("/api/method/frappe.client.get", {"doctype": "GP Project", "name": "1"}),
				("/api/method/run_doc_method", {"docs": '{"doctype": "GP Poll", "name": "1"}'}),
				(f"/api/v2/document/User/{self.guest.name}",),
				("/", {"cmd": "frappe.client.get_list", "doctype": "GP Discussion"}),
				("/g", {"cmd": "frappe.client.get_list", "doctype": "GP Discussion"}),
				("/api/method/frappe.client.save", {"doc": '{"doctype": "GP Comment", "name": "1"}'}),
				("/api/v2/method/run_doc_method", {"document": {"doctype": "GP Discussion", "name": "1"}}),
				("/api/method/frappe.client.insert_many", {"docs": '[{"doctype": "GP Poll"}]'}),
				("/api/method/frappe.desk.search.search_link",),
			):
				with self.subTest(path=path):
					self.assertEqual(response_for(raw, path, *form).get_json(), cleaned)
			for path, *form in (
				("/api/method/helpdesk.api.get_tickets",),
				("/api/v2/document/ToDo/1",),
				("/api/method/frappe.client.get_list", {"doctype": "ToDo"}),
				("/api/method/frappe.desk.query_report.run", {"report_name": "ToDo"}),
				(f"/api/v2/document/User/{self.member.name}",),
				("/g/discussions",),
			):
				with self.subTest(path=path):
					self.assertEqual(response_for(raw, path, *form).get_json(), raw)
			download = response_for(
				raw,
				"/api/method/gameplan.api.get_user_info",
				headers={"Content-Disposition": 'attachment; filename="data.json"'},
			)
			self.assertEqual((download.status_code, download.get_json()), (200, raw))
			passthrough = Response(
				iter([b'{"owner": "x"}']), content_type="application/json", direct_passthrough=True
			)
			hide_guest_identity_data(passthrough, api_request("/api/method/gameplan.api.get_user_info"))
			self.assertEqual(passthrough.status_code, 200)


class TestPublicLists(PublicContentTestCase):
	def client_list(self, doctype, **kwargs):
		with switched_on(), self.as_user(ANONYMOUS):
			return get_client_list(doctype=doctype, limit=100, **kwargs)

	def test_direct_and_spa_public_lists_clean_rows_and_clamp_pagination(self):
		for requested, expected in ((-1, 1), (1000000, public_lists.MAX_ROWS)):
			with switched_on(), self.as_user(ANONYMOUS):
				with patch.object(Engine, "get_query", autospec=True, side_effect=Engine.get_query) as query:
					get_client_list(doctype="GP Comment", fields=["name"], start=-1, limit=requested)
				calls = [c for c in query.call_args_list if c.kwargs.get("table") == "GP Comment"]
			self.assertTrue(calls)
			self.assertEqual((calls[0].kwargs["limit"], calls[0].kwargs["offset"]), (expected, 0))

		queries = {
			"GP Comment": ["name", "content", "owner", "creation", "modified", "edited_at", "deleted_at"],
			"GP Poll": [
				"name",
				"title",
				"owner",
				{"options": ["name", "title", "idx", "percentage"]},
				{"votes": ["user", "option"]},
			],
		}
		for doctype in PUBLIC_FIELDS:
			queries.setdefault(doctype, ["*"])
		for doctype, fields in queries.items():
			with self.subTest(doctype=doctype):
				rows = self.client_list(doctype, fields=fields)
				self.assertTrue(rows, f"{doctype} lists nothing")
				self.assert_carries_no_user_ids(rows, doctype)
		comment = self.client_list(
			"GP Comment", fields=queries["GP Comment"], filters={"reference_name": self.discussion.name}
		)[0]
		self.assertEqual(comment.owner, self.second_handle)
		poll = self.client_list(
			"GP Poll", fields=queries["GP Poll"], filters={"discussion": self.discussion.name}
		)
		self.assertEqual(poll[0].votes, [])

		with switched_on(), self.as_user(self.member.name):
			signed_comment = get_client_list(
				doctype="GP Comment",
				fields=["name", "owner", "modified_by"],
				filters={"owner": self.second_member.name},
				order_by="owner asc",
			)[0]
			signed_feed = get_discussions(limit=100)
		self.assertEqual(signed_comment.owner, self.second_member.name)
		self.assertIn(self.member.name, {row.owner for row in signed_feed})

	def test_anonymous_lists_refuse_disallowed_columns_filters_sorts_and_grouping(self):
		for fields in (
			["modified_by"],
			["owner as author"],
			["`tabGP Comment`.owner"],
			["_comments"],
			["count(owner)"],
			[{"reactions": ["user as who"]}],
			[{"members": ["user"], "votes": ["user"]}],
		):
			with self.subTest(fields=fields), self.assertRaises(frappe.PermissionError):
				self.client_list("GP Comment", fields=fields)
		for kwargs in (
			{"filters": {"owner": self.member.name}},
			{"filters": [["owner", "=", self.member.name]]},
			{"filters": [["GP Comment", "modified_by", "=", self.member.name]]},
			{"filters": {"reactions.user": self.member.name}},
			{"filters": [["GP Poll", "title", "=", "Payload Poll"]]},
			{"filters": [42]},
			{"order_by": "owner asc"},
			{"order_by": "creation asc, modified_by desc"},
			{"group_by": "owner"},
			{"parent": "GP Discussion"},
		):
			with self.subTest(**kwargs), self.assertRaises(frappe.PermissionError):
				self.client_list("GP Comment", fields=["name"], **kwargs)
		for filters in (
			{"reference_name": self.discussion.name},
			[["reference_name", self.discussion.name]],
			[["reference_name", "=", self.discussion.name]],
			[["GP Comment", "reference_name", "=", self.discussion.name]],
			[{"reference_doctype": "GP Discussion"}, ["reference_name", "=", self.discussion.name]],
		):
			with self.subTest(filters=filters):
				rows = self.client_list(
					"GP Comment", fields=["name"], filters=filters, order_by="creation asc"
				)
				self.assertEqual([row.name for row in rows], [self.comment.name])

	def test_public_feed_cleans_rows_refuses_person_filters_and_hides_moved_previews(self):
		with switched_on(), self.as_user(ANONYMOUS):
			feed = get_discussions(limit=100)
			for filters in ({"participator": self.member.name}, {"owner": self.member.name}):
				with self.subTest(filters=filters), self.assertRaises(frappe.PermissionError):
					get_discussions(filters=filters, limit=100)
		self.assertIn(str(self.discussion.name), {str(row.name) for row in feed})
		self.assert_carries_no_user_ids(feed, "feed")
		row = next(r for r in feed if str(r.name) == str(self.discussion.name))
		self.assertEqual(row.owner, self.member_handle)
		self.assertTrue(row.ongoing_polls)

		# Moved comments and polls must not preview on their old public thread.
		public_discussion = create_discussion("Public Preview Thread", self.space, owner=self.member)
		comment = create_comment(public_discussion, content="<p>Private reply content</p>", owner=self.member)
		public_discussion2 = create_discussion("Public Poll Thread", self.space, owner=self.member)
		with self.as_user(self.member):
			c = frappe.get_doc("GP Comment", comment.name)
			c.reference_name = self.hidden_discussion.name
			c.save()
			poll = create_poll("Secret Poll Question", public_discussion2)
			p = frappe.get_doc("GP Poll", poll.name)
			p.discussion = self.hidden_discussion.name
			p.save()
		with switched_on(), self.as_user(ANONYMOUS):
			self.assertIsNone(
				get_discussions(filters={"name": public_discussion.name}, limit=10)[0].last_comment_content
			)
			self.assertIsNone(
				get_discussions(filters={"name": public_discussion2.name}, limit=10)[0].last_poll_title
			)

	def test_public_list_endpoints_clean_rows_enforce_allowlist_and_bound_pagination(self):
		def call(endpoint, **kwargs):
			with switched_on(), self.as_user(ANONYMOUS):
				return getattr(public_lists, endpoint)(**kwargs)

		for endpoint, doctype, filters in (
			("communities", "GP Team", {"name": self.community.name}),
			("spaces", "GP Project", {"name": self.space.name}),
			("comments", "GP Comment", {"reference_name": self.discussion.name}),
			("polls", "GP Poll", {"discussion": self.discussion.name}),
		):
			with self.subTest(endpoint=endpoint):
				rows = call(
					endpoint,
					fields=json.dumps(["*", *({t: ["name"]} for t in TABLE_FIELDS[doctype])]),
					filters=json.dumps(filters),
				)
				self.assertEqual(len(rows), 1)
				self.assert_carries_no_user_ids(rows, endpoint)
		with self.assertRaises(frappe.PermissionError):
			call("comments", fields=json.dumps(["modified_by"]))
		with self.assertRaises(frappe.PermissionError):
			call("comments", fields=json.dumps(["name"]), filters=json.dumps({"owner": self.member.name}))
		for raw_limit, expected in (("1000000", public_lists.MAX_ROWS), ("-1", 1)):
			with patch("gameplan.public_lists.get_list") as mocked:
				call("comments", limit=raw_limit)
			self.assertEqual(mocked.call_args.kwargs["limit"], expected)
		with patch("gameplan.public_lists.get_list", return_value=[frappe._dict(name="comment")]):
			call("comments", limit=1)
			self.assertTrue(frappe.response["has_next_page"])
			call("comments", limit=2)
			self.assertFalse(frappe.response["has_next_page"])


class TestPublicProfiles(PublicContentTestCase):
	def profiles(self, handles, user=ANONYMOUS, on=True):
		with switched_on(on), self.as_user(user):
			return get_public_user_info(handles)

	def test_public_profiles_return_only_enabled_public_authors_when_enabled(self):
		profiles = self.profiles([self.member_handle, self.second_handle])
		self.assertEqual({p["handle"] for p in profiles}, {self.member_handle, self.second_handle})
		for profile in profiles:
			self.assertEqual(
				set(profile),
				{"handle", "full_name", "image", "image_background_color", "is_image_background_removed"},
			)
		self.assert_carries_no_user_ids(profiles, "profiles")
		outsider_handle = handles_for([self.outsider.name])[self.outsider.name]
		admin_handle = handles_for([self.admin.name])[self.admin.name]
		self.assertEqual(self.profiles([outsider_handle, admin_handle]), [])
		self.assertEqual(self.profiles([self.member_handle], on=False), [])
		self.space.reload()
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(self.profiles([self.member_handle]), [])

	def test_discussion_actors_are_resolved_with_three_batched_queries(self):
		actors = (self.member.name, self.second_member.name, self.outsider.name, self.admin.name)
		frappe.db.set_value(
			"GP Discussion",
			self.discussion.name,
			dict(zip(("owner", "last_post_by", "closed_by", "pinned_by"), actors, strict=True)),
		)
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			self.assertEqual(public_authors(actors), set(actors))
		self.assertEqual(sql.call_count, 3)


class TestDoorsAroundTheCleaning(PublicContentTestCase):
	def route(self, path, method="GET", user=ANONYMOUS):
		with self.as_request(path, method=method, user=user), switched_on():
			refuse_generic_routes_for_anonymous()

	def test_generic_routes_guard_blocks_uncleaned_anonymous_routes_only(self):
		self.assertIn(
			"gameplan.public_access.refuse_generic_routes_for_anonymous", frappe.get_hooks("before_request")
		)
		name = self.discussion.name
		for method, path in (
			("GET", "/api/resource/GP Discussion"),
			("GET", f"/api/resource/GP Discussion/{name}"),
			("GET", "/api/v1/resource/GP Comment"),
			("GET", "/api/v2/document/GP Discussion"),
			("GET", "/api/v2/document/GP%20Discussion"),
			("GET", f"/api/v2/document/GP Discussion/{name}/copy"),
			("GET", "/api/v2/doctype/GP Comment/count"),
			("POST", "/api/v2/document/GP Poll"),
			("GET", "/api/v2/document/gp discussion"),
			("GET", "/api/resource/Gp%20Comment"),
			("GET", f"/api/v2/document/gp discussion/{name}"),
		):
			with self.subTest(refused=path), self.assertRaises(frappe.PermissionError):
				self.route(path, method)
		for method, path in (
			("GET", f"/api/v2/document/GP Discussion/{name}"),
			("POST", f"/api/v2/document/GP Discussion/{name}/method/react"),
			("GET", "/api/v2/method/gameplan.extends.client.get_list"),
			("GET", "/api/resource/Blog Post"),
			("GET", "/login"),
		):
			with self.subTest(allowed=path):
				self.route(path, method)
		self.route("/api/resource/GP Discussion", user=self.member.name)

	def test_realtime_and_presence_guards_block_anonymous_and_guest_doctype_rooms(self):
		self.assertEqual(
			frappe.override_whitelisted_method("frappe.realtime.has_permission"),
			"gameplan.public_access.realtime_has_permission",
		)
		with switched_on(), self.as_user(ANONYMOUS):
			for doctype in PUBLIC_FIELDS:
				for spelling in (doctype, doctype.lower(), f" {doctype.upper()} "):
					with self.subTest(doctype=spelling), self.assertRaises(frappe.PermissionError):
						realtime_has_permission(spelling, "")
			for name in (self.discussion.name, self.hidden_discussion.name):
				with self.subTest(name=name), self.assertRaises(frappe.PermissionError):
					realtime_has_permission("GP Discussion", str(name))
		with switched_on(), self.as_user(self.guest):
			self.assertFalse(can_view_presence())
			self.assertTrue(realtime_has_permission("GP Discussion", str(self.discussion.name)))
			with self.assertRaises(frappe.PermissionError):
				realtime_has_permission("GP Discussion")
			with self.assertRaises(frappe.PermissionError):
				realtime_has_permission("GP Discussion", str(self.hidden_discussion.name))
			with self.assertRaises(frappe.PermissionError):
				realtime_has_permission("GP Discussion", str(self.discussion.name), ptype="delete")
		with switched_on(), self.as_user(self.member.name):
			self.assertTrue(can_view_presence())
			self.assertTrue(realtime_has_permission("GP Comment", ""))
			self.assertTrue(realtime_has_permission("GP Discussion", str(self.discussion.name)))
			with patch("frappe.realtime.has_permission", autospec=lambda doctype, name: True):
				self.assertTrue(realtime_has_permission("GP Discussion", str(self.discussion.name)))
