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
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC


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
		self.search._ensure_fts_table()
		corpus = [*self.discussions.values(), self.comment, self.task, self.page, self.task_comment]
		self.search._index_documents([self.search.prepare_document(doc) for doc in corpus])

	def anonymous_search(self, query="forumneedle", filters=None):
		with self.as_user("Guest"):
			return search_sqlite(query, filters)

	def result_ids(self, response):
		return {result["id"] for result in response["results"]}

	def test_guest_search_respects_grants_never_public_doctypes_handles_and_switch_off(self):
		never_public = {f"{doc.doctype}:{doc.name}" for doc in (self.task, self.page, self.task_comment)}
		public = {f"{doc.doctype}:{doc.name}" for doc in (self.public_discussion, self.comment)}
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")

		with self.as_user(self.guest):
			ids = self.result_ids(search_sqlite("forumneedle"))
			options = get_search_filter_options()
		self.assertLessEqual(public, ids)
		self.assertFalse(ids & never_public)
		self.assertFalse({"GP Task", "GP Page"} & {d for d, count in options["doctypes"].items() if count})

		grant_guest_access(self.guest, private)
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

		grant_guest_access(self.guest, self.public_space)
		granted = (
			public
			| never_public
			| {f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"}
		)
		with self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("forumneedle")), granted)
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0), self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("forumneedle")), granted)

	def test_guest_search_rechecks_live_moves_edits_and_deletions_without_reindexing(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": private.name, "team": private.team}
		)
		with self.as_user(self.guest):
			ids = self.result_ids(search_sqlite("forumneedle"))
			self.assertNotIn(f"GP Discussion:{self.public_discussion.name}", ids)
			self.assertNotIn(f"GP Comment:{self.comment.name}", ids)
		frappe.db.set_value(
			"GP Discussion",
			self.public_discussion.name,
			{"project": self.public_space.name, "team": self.public_space.team},
		)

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

	def test_anonymous_search_visibility_metadata_narrowing_filters_and_live_titles(self):
		response = self.anonymous_search()
		public = {f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"}
		self.assertEqual(self.result_ids(response), public)
		self.assertEqual(response["summary"]["total_matches"], 2)

		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")
		self.assertTrue(handle)
		for result in response["results"]:
			self.assertEqual(result["author"], handle)
			self.assertNotIn("owner", result)
			self.assertNotIn("bm25_score", result)
		self.assertNotIn(self.member.name, json.dumps(response))

		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		self.assertEqual(self.anonymous_search(filters={"project": [str(private.name)]})["results"], [])
		self.assertEqual(self.anonymous_search(filters={"team": [private.team]})["results"], [])
		mixed = self.anonymous_search(filters={"project": [str(private.name), str(self.public_space.name)]})
		self.assertEqual(self.result_ids(mixed), public)
		for doctype in ("GP Task", "GP Page"):
			self.assertEqual(self.anonymous_search(filters={"doctype": [doctype]})["results"], [])
		self.assertEqual(
			self.result_ids(self.anonymous_search(filters={"doctype": ["GP Comment"]})),
			{f"GP Comment:{self.comment.name}"},
		)

		# Modified timestamp bump (e.g. reaction) keeps unchanged text searchable; reply gets live title.
		frappe.db.set_value("GP Comment", self.comment.name, "modified", frappe.utils.now())
		frappe.db.set_value("GP Discussion", self.public_discussion.name, "title", "Renamed forum thread")
		reply_res = self.anonymous_search("forumneedle reply")
		result = next(r for r in reply_res["results"] if r["id"] == f"GP Comment:{self.comment.name}")
		self.assertEqual(result["reference_title"], "Renamed forum thread")

		# Titles and snippets are escaped exactly once.
		title = """Tom & Jerry's "forumneedle" show"""
		post = create_discussion(
			title, self.public_space, content=f"<p>{escape(title)}</p>", owner=self.member
		)
		self.search._index_documents([self.search.prepare_document(post)])
		escaped = next(
			r for r in self.anonymous_search()["results"] if r["id"] == f"GP Discussion:{post.name}"
		)
		for field in ("title", "content"):
			self.assertIn("<mark>forumneedle</mark>", escaped[field])
			self.assertNotIn('"', escaped[field])
			self.assertIn(title, unescape(escaped[field].replace("<mark>", "").replace("</mark>", "")))

	def test_anonymous_search_rejects_bad_filters_queries_spelling_leak_and_disabled_modes(self):
		for field in ("owner", "author", "tags", "project) OR 1=1 --"):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				self.anonymous_search(filters={field: [self.member.name]})
		for filters in (
			"not json",
			"[]",
			{"project": [["!=", ""]]},
			{"project": ["x"] * 21},
			{"project": ["x" * 141]},
		):
			with self.subTest(filters=filters), self.assertRaises(frappe.ValidationError):
				self.anonymous_search(filters=filters)
		for query in ("x" * 201, "word " * 13):
			with self.assertRaises(frappe.ValidationError):
				self.anonymous_search(query)
		with self.assertRaises(TypeError):
			self.anonymous_search(["forumneedle"])
		self.assertEqual(self.anonymous_search(" ")["results"], [])
		self.assertEqual(self.anonymous_search("a")["results"], [])

		with patch.object(
			GameplanSearch, "_find_similar_words", side_effect=AssertionError("private vocabulary read")
		):
			typo = self.anonymous_search("forumnedle")
		self.assertIsNone(typo["summary"]["corrected_words"])
		self.assertIsNone(typo["summary"]["corrected_query"])

		for settings in ({"gameplan_public_access_enabled": 0}, {"gameplan_demo_enabled": 1}):
			with patch.dict(frappe.conf, settings):
				with self.assertRaises(frappe.PermissionError):
					self.anonymous_search()
				with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
					get_search_filter_options()
		with patch.dict(frappe.conf, disable_gameplan_search=1):
			self.assertEqual(self.anonymous_search()["results"], [])
		self.assertEqual(ANONYMOUS_RATE_LIMITS["gameplan.api.search_sqlite"], 30)
		self.assertEqual(ANONYMOUS_RATE_LIMITS["gameplan.api.get_search_filter_options"], 30)

	def test_filters_and_sorts_browse_without_a_query_within_the_same_access(self):
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		public = {f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"}
		with self.as_user("Guest"):
			by_space = search_sqlite("", {"project": [str(self.public_space.name), str(private.name)]})
			sorted_only = search_sqlite("a", sort_by="comments_count desc")
			self.assertEqual(search_sqlite("")["results"], [])
		self.assertEqual((self.result_ids(by_space), self.result_ids(sorted_only)), (public, public))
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

	def test_live_revocations_archives_moves_and_deletions_apply_without_reindexing(self):
		# Soft-delete, archive/unarchive, tier change, move, and delete must all apply live.
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		self.assertEqual(
			self.result_ids(self.anonymous_search()), {f"GP Discussion:{self.public_discussion.name}"}
		)
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", None)
		self.public_space.reload()
		self.public_space.archive()
		self.assertEqual(self.anonymous_search()["results"], [])
		self.public_space.unarchive()
		self.assertTrue(self.anonymous_search()["results"])

		team = frappe.get_doc("GP Team", self.public_space.team)
		team.archive()
		self.assertEqual(self.anonymous_search()["results"], [])
		team.unarchive()

		self.public_space.reload()
		self.public_space.set_visibility(VISIBILITY_GENERAL)
		self.assertEqual(self.anonymous_search()["results"], [])
		self.public_space.set_visibility(VISIBILITY_PUBLIC)

		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": private.name, "team": private.team}
		)
		self.assertEqual(self.anonymous_search()["results"], [])
		frappe.db.set_value(
			"GP Discussion",
			self.public_discussion.name,
			{"project": self.public_space.name, "team": self.public_space.team},
		)
		frappe.db.delete("GP Discussion", {"name": self.public_discussion.name})
		self.assertEqual(self.anonymous_search()["results"], [])

	def test_content_fingerprints_block_stale_removed_text_and_legacy_indexes(self):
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

		# Missing index or index without content_hash returns empty until rebuilt.
		self.search.drop_index()
		self.assertEqual(self.anonymous_search()["results"], [])
		legacy_schema = {
			**self.search.schema,
			"metadata_fields": [f for f in self.search.schema["metadata_fields"] if f != "content_hash"],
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

	def test_facets_cap_batched_queries_and_member_search_behavior(self):
		with (
			self.as_user("Guest"),
			patch.object(PublicGameplanSearch, "index_exists", return_value=True),
			patch.object(PublicGameplanSearch, "_get_connection", side_effect=AssertionError("facet scan")),
		):
			options = get_search_filter_options()
		self.assertEqual((options["authors"], options["tags"]), ({}, {}))
		self.assertIn(str(self.public_space.name), options["projects"])
		self.assertIn(self.public_space.team, options["teams"])
		for key, space in self.spaces.items():
			if key != (VISIBILITY_GENERAL, VISIBILITY_PUBLIC):
				self.assertNotIn(str(space.name), options["projects"])
		self.assertTrue(all(c == 0 for c in options["projects"].values()))
		self.assertTrue(all(c == 0 for c in options["teams"].values()))
		self.assertEqual(set(options["doctypes"]), {"GP Discussion", "GP Comment"})

		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			response = self.anonymous_search()
		self.assertLessEqual(queries.call_count, 6)
		self.assertLessEqual(len(response["results"]), MAX_PUBLIC_RESULTS)
		extra = [
			create_discussion(
				f"forumneedle result {i}", self.public_space, content="forumneedle body", owner=self.member
			)
			for i in range(MAX_PUBLIC_RESULTS + 5)
		]
		self.search._index_documents([self.search.prepare_document(doc) for doc in extra])
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			response = self.anonymous_search()
		self.assertEqual(len(response["results"]), MAX_PUBLIC_RESULTS)
		self.assertLessEqual(queries.call_count, 6)

		# Signed-in members keep private search, author filters, and unbounded filter lists.
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		private.reload()
		private.add_member(self.member.name)
		private.save(ignore_permissions=True)
		with self.as_user(self.member):
			priv_res = search_sqlite(
				"forumneedle", filters={"owner": [self.member.name], "project": [str(private.name)]}
			)
			big_res = search_sqlite("forumneedle", filters={"project": [str(self.public_space.name)] * 21})
		self.assertEqual(
			self.result_ids(priv_res),
			{f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"},
		)
		self.assertIn(f"GP Discussion:{self.public_discussion.name}", self.result_ids(big_res))
