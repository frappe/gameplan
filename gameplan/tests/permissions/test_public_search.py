# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous search must not turn a stale shared index into a permission bypass."""

import json
from html import escape, unescape
from unittest.mock import patch

import frappe

from gameplan.api import get_search_filter_options, search_sqlite
from gameplan.public_access import ANONYMOUS_RATE_LIMITS
from gameplan.public_search import MAX_PUBLIC_RESULTS, PublicGameplanSearch
from gameplan.search_sqlite import GameplanSearch
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_discussion,
	create_page,
	create_task,
	create_visibility_matrix,
	grant_guest_access,
)
from gameplan.tests.search_isolation import IsolatedSearchIndex
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
)


class TestPublicSearch(IsolatedSearchIndex, GameplanTestCase):
	INDEX_NAME = "test_gameplan_public_search.db"

	def setUp(self):
		super().setUp()
		self.isolate_search_index()
		self.enterContext(patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0))
		self.spaces = create_visibility_matrix("Search", community_members=[self.member])
		self.discussions = {
			key: create_discussion(
				"forumneedle discussion", space, content="forumneedle body", owner=self.member
			)
			for key, space in self.spaces.items()
		}
		self.public_space = self.spaces[(VISIBILITY_GENERAL, VISIBILITY_PUBLIC)]
		self.public_discussion = self.discussions[(VISIBILITY_GENERAL, VISIBILITY_PUBLIC)]
		self.comment = create_comment(self.public_discussion, content="forumneedle reply", owner=self.member)
		self.task = create_task("forumneedle internal task", self.public_space, owner=self.member)
		self.task.description = "forumneedle internal task body"
		self.task.save(ignore_permissions=True)
		self.page = create_page("forumneedle internal page", self.public_space, owner=self.member)
		self.task_comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=self.task.name,
			content="forumneedle task reply",
		).insert(ignore_permissions=True)
		self.search = PublicGameplanSearch()
		self.search.drop_index()
		# Index this test's corpus only, not unrelated records left on the disposable site.
		self.search._ensure_fts_table()
		corpus = [*self.discussions.values(), self.comment, self.task, self.page, self.task_comment]
		self.search._index_documents([self.search.prepare_document(doc) for doc in corpus])

	def anonymous_search(self, query="forumneedle", filters=None):
		with self.as_user("Guest"):
			return search_sqlite(query, filters)

	def result_ids(self, response):
		return {result["id"] for result in response["results"]}

	def test_guest_search_keeps_grants_and_masks_author_filters_and_facets(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		grant_guest_access(self.guest, private)
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")
		with self.as_user(self.guest):
			response = search_sqlite("forumneedle", {"owner": [handle]})
			options = get_search_filter_options()
			with self.assertRaises(frappe.PermissionError):
				search_sqlite("forumneedle", {"owner": [self.member.name]})
		self.assertIn(
			f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}",
			self.result_ids(response),
		)
		self.assertIn(handle, options["authors"])
		self.assertNotIn(self.member.name, json.dumps([response, options]))
		self.assertEqual(response["summary"]["applied_filters"]["owner"], [handle])

	def test_guest_search_finds_tasks_and_pages_only_in_spaces_they_were_invited_to(self):
		never_public = {f"{doc.doctype}:{doc.name}" for doc in (self.task, self.page, self.task_comment)}
		public = {f"{doc.doctype}:{doc.name}" for doc in (self.public_discussion, self.comment)}
		with self.as_user(self.guest):
			ids = self.result_ids(search_sqlite("forumneedle"))
			options = get_search_filter_options()
		self.assertLessEqual(public, ids)
		self.assertFalse(ids & never_public)
		self.assertFalse({"GP Task", "GP Page"} & {d for d, count in options["doctypes"].items() if count})

		grant_guest_access(self.guest, self.public_space)
		with self.as_user(self.guest):
			ids = self.result_ids(search_sqlite("forumneedle"))
		self.assertLessEqual(public | never_public, ids)

	def test_guest_search_rechecks_moved_discussions_and_parent_replies_without_reindexing(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": private.name, "team": private.team}
		)
		with self.as_user(self.guest):
			self.assertNotIn(
				f"GP Discussion:{self.public_discussion.name}", self.result_ids(search_sqlite("forumneedle"))
			)
			self.assertNotIn(f"GP Comment:{self.comment.name}", self.result_ids(search_sqlite("forumneedle")))

	def test_guest_search_rechecks_deleted_and_edited_rows(self):
		for doctype, name, values in (
			("GP Discussion", self.public_discussion.name, {"content": "New text", "title": "New title"}),
			("GP Comment", self.comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Comment", self.task_comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Task", self.task.name, {"description": "New description", "title": "New task"}),
			("GP Page", self.page.name, {"content": "New page", "title": "New page"}),
		):
			frappe.db.set_value(doctype, name, values)
		with self.as_user(self.guest):
			self.assertEqual(search_sqlite("forumneedle")["results"], [])

	def test_guest_private_search_still_works_with_public_switch_off(self):
		grant_guest_access(self.guest, self.public_space)
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0), self.as_user(self.guest):
			ids = self.result_ids(search_sqlite("forumneedle"))
		self.assertEqual(
			ids,
			{
				f"{doc.doctype}:{doc.name}"
				for doc in (self.public_discussion, self.comment, self.task, self.page, self.task_comment)
			},
		)

	def test_only_the_anonymous_anonymous_pair_returns_discussions_and_replies(self):
		response = self.anonymous_search()
		self.assertEqual(
			self.result_ids(response),
			{f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"},
		)
		self.assertEqual(response["summary"]["total_matches"], 2)

	def test_anonymous_metadata_has_handles_not_emails_or_private_ranking_fields(self):
		response = self.anonymous_search()
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")
		self.assertTrue(handle)
		for result in response["results"]:
			self.assertEqual(result["author"], handle)
			self.assertNotIn("owner", result)
			self.assertNotIn("bm25_score", result)
		self.assertNotIn(self.member.name, json.dumps(response))

	def test_selected_space_filters_only_narrow_public_permissions(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		self.assertEqual(self.anonymous_search(filters={"project": [str(private.name)]})["results"], [])
		mixed = self.anonymous_search(filters={"project": [str(private.name), str(self.public_space.name)]})
		self.assertEqual(self.result_ids(mixed), self.result_ids(self.anonymous_search()))

	def test_community_and_type_filters_cannot_reveal_internal_content(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		self.assertEqual(self.anonymous_search(filters={"team": [private.team]})["results"], [])
		for doctype in ("GP Task", "GP Page"):
			self.assertEqual(self.anonymous_search(filters={"doctype": [doctype]})["results"], [])
		response = self.anonymous_search(filters={"doctype": ["GP Comment"]})
		self.assertEqual(self.result_ids(response), {f"GP Comment:{self.comment.name}"})

	def test_author_and_arbitrary_sql_filters_are_refused(self):
		for field in ("owner", "author", "tags", "project) OR 1=1 --"):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				self.anonymous_search(filters={field: [self.member.name]})

	def test_malformed_and_large_filters_are_refused(self):
		for filters in (
			"not json",
			"[]",
			{"project": [["!=", ""]]},
			{"project": ["x"] * 21},
			{"project": ["x" * 141]},
		):
			with self.subTest(filters=filters), self.assertRaises(frappe.ValidationError):
				self.anonymous_search(filters=filters)

	def test_query_size_and_type_are_bounded(self):
		for query in ("x" * 201, "word " * 13):
			with self.assertRaises(frappe.ValidationError):
				self.anonymous_search(query)
		with self.assertRaises(TypeError):
			self.anonymous_search(["forumneedle"])
		self.assertEqual(self.anonymous_search(" ")["results"], [])
		self.assertEqual(self.anonymous_search("a")["results"], [])

	def test_filters_and_sorts_browse_without_a_query_within_the_same_access(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		public = {f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"}
		with self.as_user("Guest"):
			by_space = search_sqlite("", {"project": [str(self.public_space.name), str(private.name)]})
			sorted_only = search_sqlite("a", sort_by="comments_count desc")
			self.assertEqual(search_sqlite("")["results"], [])
		self.assertEqual(self.result_ids(by_space), public)
		self.assertEqual(self.result_ids(sorted_only), public)
		replies = frappe.db.get_value("GP Discussion", self.public_discussion.name, "comments_count")
		self.assertTrue(replies)
		discussion = next(r for r in sorted_only["results"] if r["doctype"] == "GP Discussion")
		self.assertEqual(discussion["comments_count"], replies)

		grant_guest_access(self.guest, private)
		granted = (
			f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"
		)
		with self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("", {"project": [str(private.name)]})), {granted})
			self.assertIn(granted, self.result_ids(search_sqlite("", sort_by="last_post_at desc")))
			self.assertEqual(search_sqlite("")["results"], [])

	def test_spelling_suggestions_never_read_the_shared_private_vocabulary(self):
		with patch.object(
			GameplanSearch, "_find_similar_words", side_effect=AssertionError("private vocabulary read")
		):
			response = self.anonymous_search("forumnedle")
		self.assertIsNone(response["summary"]["corrected_words"])
		self.assertIsNone(response["summary"]["corrected_query"])

	def test_tier_revocation_is_immediate_without_reindexing(self):
		self.public_space.reload()
		self.public_space.set_visibility(VISIBILITY_GENERAL)
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_archived_space_is_removed_without_reindexing(self):
		self.public_space.reload()
		self.public_space.archive()
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_archived_community_is_removed_without_reindexing(self):
		frappe.get_doc("GP Team", self.public_space.team).archive()
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_moved_discussion_and_its_stale_comments_are_removed(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		# Do not drain the asynchronous FTS queue: it must still hold the old public space.
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": private.name, "team": private.team}
		)
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_deleted_discussion_and_orphaned_indexed_comments_are_removed(self):
		frappe.db.delete("GP Discussion", {"name": self.public_discussion.name})
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_soft_deleted_comment_is_removed_without_reindexing(self):
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		self.assertEqual(
			self.result_ids(self.anonymous_search()), {f"GP Discussion:{self.public_discussion.name}"}
		)

	def test_removed_private_text_is_not_searchable_after_publication(self):
		space = self.spaces[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		discussion = self.discussions[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		comment = create_comment(discussion, content="removedsecret reply", owner=self.member)
		frappe.db.set_value(
			"GP Discussion",
			discussion.name,
			{"title": "removedsecret title", "content": "removedsecret body"},
		)
		discussion.reload()
		self.search._index_documents([self.search.prepare_document(doc) for doc in (discussion, comment)])
		# Leave the index unchanged, as when edits are waiting in the indexing queue.
		for doc in (discussion, comment):
			frappe.db.set_value(doc.doctype, doc.name, "content", "replacementneedle public text")
		frappe.db.set_value("GP Discussion", discussion.name, "title", "replacementneedle title")
		frappe.get_doc("GP Project", space.name).set_visibility(VISIBILITY_PUBLIC)
		self.assertEqual(self.anonymous_search("removedsecret")["results"], [])
		for doc in (discussion, comment):
			doc.reload()
		self.search._index_documents([self.search.prepare_document(doc) for doc in (discussion, comment)])
		response = self.anonymous_search("replacementneedle")
		self.assertEqual(
			self.result_ids(response), {f"{doc.doctype}:{doc.name}" for doc in (discussion, comment)}
		)
		self.assertNotIn("removedsecret", json.dumps(response))

	def test_reactions_do_not_make_unchanged_text_disappear_from_search(self):
		frappe.db.set_value("GP Comment", self.comment.name, "modified", frappe.utils.now())
		self.assertIn(f"GP Comment:{self.comment.name}", self.result_ids(self.anonymous_search()))

	def test_indexes_without_fingerprints_are_not_read_until_rebuilt(self):
		self.search.drop_index()
		legacy_schema = {
			**self.search.schema,
			"metadata_fields": [
				field for field in self.search.schema["metadata_fields"] if field != "content_hash"
			],
		}
		with patch.object(self.search, "schema", legacy_schema):
			self.search._ensure_fts_table()
		self.assertFalse(self.search.index_exists())
		self.assertEqual(self.anonymous_search()["results"], [])
		self.search.drop_index()
		self.search._ensure_fts_table()
		self.search._index_documents([self.search.prepare_document(self.public_discussion)])
		self.assertTrue(self.search.index_exists())
		self.assertEqual(
			self.result_ids(self.anonymous_search()), {f"GP Discussion:{self.public_discussion.name}"}
		)

	def test_disabled_public_access_and_demo_mode_fail_closed(self):
		for settings in ({"gameplan_public_access_enabled": 0}, {"gameplan_demo_enabled": 1}):
			with patch.dict(frappe.conf, settings):
				with self.assertRaises(frappe.PermissionError):
					self.anonymous_search()
				with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
					get_search_filter_options()

	def test_filter_options_never_scan_fts_or_expose_author_and_tag_counts(self):
		with (
			self.as_user("Guest"),
			patch.object(PublicGameplanSearch, "index_exists", return_value=True),
			patch.object(PublicGameplanSearch, "_get_connection", side_effect=AssertionError("facet scan")),
		):
			options = get_search_filter_options()
		self.assertEqual(options["authors"], {})
		self.assertEqual(options["tags"], {})
		self.assertIn(str(self.public_space.name), options["projects"])
		self.assertIn(self.public_space.team, options["teams"])
		for key, space in self.spaces.items():
			if key != (VISIBILITY_GENERAL, VISIBILITY_PUBLIC):
				self.assertNotIn(str(space.name), options["projects"])
		self.assertTrue(all(count == 0 for count in options["projects"].values()))
		self.assertTrue(all(count == 0 for count in options["teams"].values()))
		self.assertEqual(set(options["doctypes"]), {"GP Discussion", "GP Comment"})

	def test_missing_index_and_disabled_search_return_empty_results(self):
		with patch.dict(frappe.conf, disable_gameplan_search=1):
			self.assertEqual(self.anonymous_search()["results"], [])
		self.search.drop_index()
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_public_results_have_a_fixed_cap_and_batched_live_queries(self):
		# Four visibility/profile reads, plus one batched title read per parent doctype
		# (discussions and tasks) for reply results.
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			response = self.anonymous_search()
		self.assertLessEqual(queries.call_count, 6)
		self.assertLessEqual(len(response["results"]), MAX_PUBLIC_RESULTS)
		extra = [
			create_discussion(
				f"forumneedle result {index}",
				self.public_space,
				content="forumneedle body",
				owner=self.member,
			)
			for index in range(MAX_PUBLIC_RESULTS + 5)
		]
		self.search._index_documents([self.search.prepare_document(doc) for doc in extra])
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			response = self.anonymous_search()
		self.assertEqual(len(response["results"]), MAX_PUBLIC_RESULTS)
		self.assertLessEqual(queries.call_count, 6)

	def test_signed_in_members_keep_private_search_and_author_filters(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		private.reload()
		private.add_member(self.member.name)
		private.save(ignore_permissions=True)
		with self.as_user(self.member):
			response = search_sqlite(
				"forumneedle", filters={"owner": [self.member.name], "project": [str(private.name)]}
			)
		self.assertEqual(
			self.result_ids(response),
			{f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"},
		)

	def test_anonymous_search_routes_are_rate_limited(self):
		self.assertEqual(ANONYMOUS_RATE_LIMITS["gameplan.api.search_sqlite"], 30)
		self.assertEqual(ANONYMOUS_RATE_LIMITS["gameplan.api.get_search_filter_options"], 30)

	def test_signed_in_filters_are_not_subject_to_anonymous_size_limits(self):
		with self.as_user(self.member):
			response = search_sqlite("forumneedle", filters={"project": [str(self.public_space.name)] * 21})
		self.assertIn(f"GP Discussion:{self.public_discussion.name}", self.result_ids(response))

	def test_titles_and_snippets_are_escaped_exactly_once(self):
		title = """Tom & Jerry's "forumneedle" show"""
		post = create_discussion(
			title, self.public_space, content=f"<p>{escape(title)}</p>", owner=self.member
		)
		self.search._index_documents([self.search.prepare_document(post)])
		response = self.anonymous_search()
		result = next(r for r in response["results"] if r["id"] == f"GP Discussion:{post.name}")
		for field in ("title", "content"):
			with self.subTest(field=field):
				value = result[field]
				self.assertIn("<mark>forumneedle</mark>", value)
				self.assertNotIn('"', value)
				plain = value.replace("<mark>", "").replace("</mark>", "")
				self.assertIn(title, unescape(plain))

	def test_reply_results_carry_the_live_title_of_their_discussion(self):
		frappe.db.set_value("GP Discussion", self.public_discussion.name, "title", "Renamed forum thread")
		response = self.anonymous_search("forumneedle reply")
		result = next(r for r in response["results"] if r["id"] == f"GP Comment:{self.comment.name}")
		self.assertEqual(result["reference_title"], "Renamed forum thread")
