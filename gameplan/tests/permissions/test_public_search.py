# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous and Guest search must not turn a stale shared index into a permission bypass."""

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

	def anonymous_search(self, query="forumneedle", filters=None, **kwargs):
		with self.as_user("Guest"):
			return search_sqlite(query, filters, **kwargs)

	def result_ids(self, response):
		return {r["id"] for r in response["results"]}

	def test_guest_search_grants_handles_switch_off_and_live_rechecks(self):
		never_public = {f"{d.doctype}:{d.name}" for d in (self.task, self.page, self.task_comment)}
		public = {f"{d.doctype}:{d.name}" for d in (self.public_discussion, self.comment)}
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		priv_id = (
			f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"
		)
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")

		# Ungranted guest sees public discussions/comments only, never tasks/pages.
		with self.as_user(self.guest):
			ids, options = self.result_ids(search_sqlite("forumneedle")), get_search_filter_options()
		self.assertLessEqual(public, ids)
		self.assertFalse(ids & never_public)
		self.assertFalse({"GP Task", "GP Page"} & {d for d, c in options["doctypes"].items() if c})

		# Live move removes moved discussion & comment without reindexing; restore before continuing.
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": private.name, "team": private.team}
		)
		with self.as_user(self.guest):
			self.assertFalse(self.result_ids(search_sqlite("forumneedle")) & public)
		frappe.db.set_value(
			"GP Discussion",
			self.public_discussion.name,
			{"project": self.public_space.name, "team": self.public_space.team},
		)

		# Granting private space adds it, supports handle filters, and allows browsing without query.
		grant_guest_access(self.guest, private)
		with self.as_user(self.guest):
			response, options = search_sqlite("forumneedle", {"owner": [handle]}), get_search_filter_options()
			with self.assertRaises(frappe.PermissionError):
				search_sqlite("forumneedle", {"owner": [self.member.name]})
			self.assertEqual(self.result_ids(search_sqlite("", {"project": [str(private.name)]})), {priv_id})
			self.assertIn(priv_id, self.result_ids(search_sqlite("", sort_by="last_post_at desc")))
			self.assertEqual(search_sqlite("")["results"], [])
		self.assertIn(priv_id, self.result_ids(response))
		self.assertIn(handle, options["authors"])
		self.assertNotIn(self.member.name, json.dumps([response, options]))
		self.assertEqual(response["summary"]["applied_filters"]["owner"], [handle])

		# Granting public space unlocks its tasks/pages too, even when public switch is off.
		grant_guest_access(self.guest, self.public_space)
		granted = public | never_public | {priv_id}
		with self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("forumneedle")), granted)
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0), self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("forumneedle")), granted)

		# Live edits/deletions without reindexing clear stale matches on public/never-public rows.
		for doctype, name, values in (
			("GP Discussion", self.public_discussion.name, {"content": "New text", "title": "New title"}),
			("GP Comment", self.comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Comment", self.task_comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Task", self.task.name, {"description": "New description", "title": "New task"}),
			("GP Page", self.page.name, {"content": "New page", "title": "New page"}),
		):
			frappe.db.set_value(doctype, name, values)
		with self.as_user(self.guest):
			self.assertEqual(self.result_ids(search_sqlite("forumneedle")), {priv_id})

	def test_anonymous_search_visibility_filters_validation_browsing_facets_and_member_search(self):
		public = {f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"}
		private = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		response = self.anonymous_search()
		self.assertEqual((self.result_ids(response), response["summary"]["total_matches"]), (public, 2))

		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")
		for r in response["results"]:
			self.assertEqual(r["author"], handle)
			self.assertNotIn("owner", r)
			self.assertNotIn("bm25_score", r)
		self.assertNotIn(self.member.name, json.dumps(response))

		for filters, expected in (
			({"project": [str(private.name)]}, set()),
			({"team": [private.team]}, set()),
			({"project": [str(private.name), str(self.public_space.name)]}, public),
			({"doctype": ["GP Task"]}, set()),
			({"doctype": ["GP Page"]}, set()),
			({"doctype": ["GP Comment"]}, {f"GP Comment:{self.comment.name}"}),
		):
			with self.subTest(filters=filters):
				self.assertEqual(self.result_ids(self.anonymous_search(filters=filters)), expected)

		# Browse without query (filter or sort) within same access.
		by_space = self.anonymous_search("", {"project": [str(self.public_space.name), str(private.name)]})
		sorted_only = self.anonymous_search("a", sort_by="comments_count desc")
		self.assertEqual((self.result_ids(by_space), self.result_ids(sorted_only)), (public, public))
		self.assertEqual(self.anonymous_search("")["results"], [])
		replies = frappe.db.get_value("GP Discussion", self.public_discussion.name, "comments_count")
		self.assertEqual(
			next(r for r in sorted_only["results"] if r["doctype"] == "GP Discussion")["comments_count"],
			replies,
		)

		# Validation, spelling-leak prevention, disabled modes, and rate limits.
		for field in ("owner", "author", "tags", "project) OR 1=1 --"):
			with self.subTest(bad_field=field), self.assertRaises(frappe.PermissionError):
				self.anonymous_search(filters={field: [self.member.name]})
		for filters in (
			"not json",
			"[]",
			{"project": [["!=", ""]]},
			{"project": ["x"] * 21},
			{"project": ["x" * 141]},
		):
			with self.subTest(bad_filter=filters), self.assertRaises(frappe.ValidationError):
				self.anonymous_search(filters=filters)
		for query in ("x" * 201, "word " * 13):
			with self.assertRaises(frappe.ValidationError):
				self.anonymous_search(query)
		with self.assertRaises(TypeError):
			self.anonymous_search(["forumneedle"])
		self.assertEqual(
			(self.anonymous_search(" ")["results"], self.anonymous_search("a")["results"]), ([], [])
		)
		with patch.object(
			GameplanSearch, "_find_similar_words", side_effect=AssertionError("private vocabulary read")
		):
			typo = self.anonymous_search("forumnedle")
		self.assertEqual(
			(typo["summary"]["corrected_words"], typo["summary"]["corrected_query"]), (None, None)
		)
		for settings in ({"gameplan_public_access_enabled": 0}, {"gameplan_demo_enabled": 1}):
			with patch.dict(frappe.conf, settings):
				with self.assertRaises(frappe.PermissionError):
					self.anonymous_search()
				with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
					get_search_filter_options()
		with patch.dict(frappe.conf, disable_gameplan_search=1):
			self.assertEqual(self.anonymous_search()["results"], [])
		self.assertEqual(
			(
				ANONYMOUS_RATE_LIMITS["gameplan.api.search_sqlite"],
				ANONYMOUS_RATE_LIMITS["gameplan.api.get_search_filter_options"],
			),
			(30, 30),
		)

		# Facets do not scan the index, live titles update on replies, escaping happens once.
		with (
			self.as_user("Guest"),
			patch.object(PublicGameplanSearch, "index_exists", return_value=True),
			patch.object(PublicGameplanSearch, "_get_connection", side_effect=AssertionError("facet scan")),
		):
			options = get_search_filter_options()
		self.assertEqual(
			(options["authors"], options["tags"], set(options["doctypes"])),
			({}, {}, {"GP Discussion", "GP Comment"}),
		)
		self.assertIn(str(self.public_space.name), options["projects"])
		self.assertIn(self.public_space.team, options["teams"])
		for key, space in self.spaces.items():
			if key != (VISIBILITY_GENERAL, VISIBILITY_PUBLIC):
				self.assertNotIn(str(space.name), options["projects"])
		self.assertTrue(all(c == 0 for c in (*options["projects"].values(), *options["teams"].values())))

		frappe.db.set_value("GP Comment", self.comment.name, "modified", frappe.utils.now())
		frappe.db.set_value("GP Discussion", self.public_discussion.name, "title", "Renamed forum thread")
		reply_res = self.anonymous_search("forumneedle reply")["results"]
		self.assertEqual(
			next(r for r in reply_res if r["id"] == f"GP Comment:{self.comment.name}")["reference_title"],
			"Renamed forum thread",
		)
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

		# Cap, batched query count, and signed-in member search behavior.
		extra = [
			create_discussion(
				f"forumneedle result {i}", self.public_space, content="forumneedle body", owner=self.member
			)
			for i in range(MAX_PUBLIC_RESULTS + 5)
		]
		self.search._index_documents([self.search.prepare_document(d) for d in extra])
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as queries:
			capped = self.anonymous_search()
		self.assertEqual(len(capped["results"]), MAX_PUBLIC_RESULTS)
		self.assertLessEqual(queries.call_count, 6)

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

	def test_live_revocations_fingerprints_and_legacy_indexes(self):
		# Soft-delete, archive/unarchive, tier change, move, and delete apply live without reindexing.
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		self.assertEqual(
			self.result_ids(self.anonymous_search()), {f"GP Discussion:{self.public_discussion.name}"}
		)
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", None)
		for target in (self.public_space, frappe.get_doc("GP Team", self.public_space.team)):
			target.reload()
			target.archive()
			self.assertEqual(self.anonymous_search()["results"], [])
			target.unarchive()
			self.assertTrue(self.anonymous_search()["results"])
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

		# Content fingerprints block stale removed text after edit + publish.
		gen_space = self.spaces[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		gen_disc = self.discussions[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		gen_comm = create_comment(gen_disc, content="removedsecret reply", owner=self.member)
		frappe.db.set_value(
			"GP Discussion", gen_disc.name, {"title": "removedsecret title", "content": "removedsecret body"}
		)
		gen_disc.reload()
		self.search._index_documents([self.search.prepare_document(d) for d in (gen_disc, gen_comm)])
		for d in (gen_disc, gen_comm):
			frappe.db.set_value(d.doctype, d.name, "content", "replacementneedle public text")
		frappe.db.set_value("GP Discussion", gen_disc.name, "title", "replacementneedle title")
		frappe.get_doc("GP Project", gen_space.name).set_visibility(VISIBILITY_PUBLIC)
		self.assertEqual(self.anonymous_search("removedsecret")["results"], [])
		for d in (gen_disc, gen_comm):
			d.reload()
		self.search._index_documents([self.search.prepare_document(d) for d in (gen_disc, gen_comm)])
		reindexed = self.anonymous_search("replacementneedle")
		self.assertEqual(self.result_ids(reindexed), {f"{d.doctype}:{d.name}" for d in (gen_disc, gen_comm)})
		self.assertNotIn("removedsecret", json.dumps(reindexed))

		# Missing/legacy index without content_hash returns empty until rebuilt; live delete hides row.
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
		frappe.db.delete("GP Discussion", {"name": self.public_discussion.name})
		self.assertEqual(self.anonymous_search()["results"], [])
