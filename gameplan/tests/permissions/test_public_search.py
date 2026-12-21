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
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.search_isolation import IsolatedSearchIndex
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC


class TestPublicSearch(IsolatedSearchIndex, GameplanTestCase):
	INDEX_NAME = "test_gameplan_public_search.db"

	def setUp(self):
		super().setUp()
		self.isolate_search_index()
		self.enterContext(patch.dict(frappe.conf, gameplan_public_access_enabled=1, gameplan_demo_enabled=0))
		self.spaces = fx.create_visibility_matrix("Search", community_members=[self.member])
		self.discussions = {
			k: fx.create_discussion(
				"forumneedle discussion", s, content="forumneedle body", owner=self.member
			)
			for k, s in self.spaces.items()
		}
		self.public_space = self.spaces[(VISIBILITY_GENERAL, VISIBILITY_PUBLIC)]
		self.public_discussion = self.discussions[(VISIBILITY_GENERAL, VISIBILITY_PUBLIC)]
		self.comment = fx.create_comment(
			self.public_discussion, content="forumneedle reply", owner=self.member
		)
		self.task = fx.create_task("forumneedle internal task", self.public_space, owner=self.member)
		self.task.description = "forumneedle internal task body"
		self.task.save(ignore_permissions=True)
		self.page = fx.create_page("forumneedle internal page", self.public_space, owner=self.member)
		self.task_comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=self.task.name,
			content="forumneedle task reply",
		).insert(ignore_permissions=True)
		self.search = PublicGameplanSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()
		self.index(*self.discussions.values(), self.comment, self.task, self.page, self.task_comment)

	def index(self, *docs):
		self.search._index_documents([self.search.prepare_document(d) for d in docs])

	def anon(self, query="forumneedle", filters=None, **kw):
		with self.as_user("Guest"):
			return search_sqlite(query, filters, **kw)

	def ids(self, response):
		return {r["id"] for r in response["results"]}

	def test_guest_search_grants_handles_switch_off_and_live_rechecks(self):
		never_pub = {f"{d.doctype}:{d.name}" for d in (self.task, self.page, self.task_comment)}
		pub = {f"{d.doctype}:{d.name}" for d in (self.public_discussion, self.comment)}
		priv = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		priv_id = (
			f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"
		)
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")

		with self.as_user(self.guest):
			ids, opts = self.ids(search_sqlite("forumneedle")), get_search_filter_options()
		self.assertTrue(pub <= ids and not (ids & never_pub))
		self.assertFalse({"GP Task", "GP Page"} & {d for d, c in opts["doctypes"].items() if c})

		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": priv.name, "team": priv.team}
		)
		with self.as_user(self.guest):
			self.assertFalse(self.ids(search_sqlite("forumneedle")) & pub)
		frappe.db.set_value(
			"GP Discussion",
			self.public_discussion.name,
			{"project": self.public_space.name, "team": self.public_space.team},
		)

		fx.grant_guest_access(self.guest, priv)
		with self.as_user(self.guest):
			resp, opts = search_sqlite("forumneedle", {"owner": [handle]}), get_search_filter_options()
			with self.assertRaises(frappe.PermissionError):
				search_sqlite("forumneedle", {"owner": [self.member.name]})
			self.assertEqual(self.ids(search_sqlite("", {"project": [str(priv.name)]})), {priv_id})
			self.assertIn(priv_id, self.ids(search_sqlite("", sort_by="last_post_at desc")))
			self.assertEqual(search_sqlite("")["results"], [])
		self.assertTrue(priv_id in self.ids(resp) and handle in opts["authors"])
		self.assertNotIn(self.member.name, json.dumps([resp, opts]))
		self.assertEqual(resp["summary"]["applied_filters"]["owner"], [handle])

		fx.grant_guest_access(self.guest, self.public_space)
		granted = pub | never_pub | {priv_id}
		with self.as_user(self.guest):
			self.assertEqual(self.ids(search_sqlite("forumneedle")), granted)
		with patch.dict(frappe.conf, gameplan_public_access_enabled=0), self.as_user(self.guest):
			self.assertEqual(self.ids(search_sqlite("forumneedle")), granted)

		for dt, name, vals in (
			("GP Discussion", self.public_discussion.name, {"content": "New text", "title": "New title"}),
			("GP Comment", self.comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Comment", self.task_comment.name, {"deleted_at": frappe.utils.now()}),
			("GP Task", self.task.name, {"description": "New description", "title": "New task"}),
			("GP Page", self.page.name, {"content": "New page", "title": "New page"}),
		):
			frappe.db.set_value(dt, name, vals)
		with self.as_user(self.guest):
			self.assertEqual(self.ids(search_sqlite("forumneedle")), {priv_id})

	def test_anonymous_search_visibility_filters_validation_browsing_facets_and_member_search(self):
		pub = {f"GP Discussion:{self.public_discussion.name}", f"GP Comment:{self.comment.name}"}
		priv = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		resp = self.anon()
		self.assertEqual((self.ids(resp), resp["summary"]["total_matches"]), (pub, 2))
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name}, "name")
		for r in resp["results"]:
			self.assertTrue(r["author"] == handle and "owner" not in r and "bm25_score" not in r)
		self.assertNotIn(self.member.name, json.dumps(resp))

		for flt, exp in (
			({"project": [str(priv.name)]}, set()),
			({"team": [priv.team]}, set()),
			({"project": [str(priv.name), str(self.public_space.name)]}, pub),
			({"doctype": ["GP Task"]}, set()),
			({"doctype": ["GP Page"]}, set()),
			({"doctype": ["GP Comment"]}, {f"GP Comment:{self.comment.name}"}),
		):
			self.assertEqual(self.ids(self.anon(filters=flt)), exp)

		by_sp = self.anon("", {"project": [str(self.public_space.name), str(priv.name)]})
		srt = self.anon("a", sort_by="comments_count desc")
		self.assertEqual((self.ids(by_sp), self.ids(srt), self.anon("")["results"]), (pub, pub, []))
		replies = frappe.db.get_value("GP Discussion", self.public_discussion.name, "comments_count")
		self.assertEqual(
			next(r for r in srt["results"] if r["doctype"] == "GP Discussion")["comments_count"], replies
		)

		for field in ("owner", "author", "tags", "project) OR 1=1 --"):
			with self.assertRaises(frappe.PermissionError):
				self.anon(filters={field: [self.member.name]})
		for flt in (
			"not json",
			"[]",
			{"project": [["!=", ""]]},
			{"project": ["x"] * 21},
			{"project": ["x" * 141]},
		):
			with self.assertRaises(frappe.ValidationError):
				self.anon(filters=flt)
		for q in ("x" * 201, "word " * 13):
			with self.assertRaises(frappe.ValidationError):
				self.anon(q)
		with self.assertRaises(TypeError):
			self.anon(["forumneedle"])
		self.assertEqual((self.anon(" ")["results"], self.anon("a")["results"]), ([], []))
		with patch.object(GameplanSearch, "_find_similar_words", side_effect=AssertionError("vocab leak")):
			typo = self.anon("forumnedle")
		self.assertEqual(
			(typo["summary"]["corrected_words"], typo["summary"]["corrected_query"]), (None, None)
		)
		for cfg in ({"gameplan_public_access_enabled": 0}, {"gameplan_demo_enabled": 1}):
			with patch.dict(frappe.conf, cfg):
				with self.assertRaises(frappe.PermissionError):
					self.anon()
				with self.as_user("Guest"), self.assertRaises(frappe.PermissionError):
					get_search_filter_options()
		with patch.dict(frappe.conf, disable_gameplan_search=1):
			self.assertEqual(self.anon()["results"], [])
		self.assertEqual(
			(
				ANONYMOUS_RATE_LIMITS["gameplan.api.search_sqlite"],
				ANONYMOUS_RATE_LIMITS["gameplan.api.get_search_filter_options"],
			),
			(30, 30),
		)

		with (
			self.as_user("Guest"),
			patch.object(PublicGameplanSearch, "index_exists", return_value=True),
			patch.object(PublicGameplanSearch, "_get_connection", side_effect=AssertionError("facet scan")),
		):
			opts = get_search_filter_options()
		self.assertEqual(
			(opts["authors"], opts["tags"], set(opts["doctypes"])), ({}, {}, {"GP Discussion", "GP Comment"})
		)
		self.assertTrue(
			str(self.public_space.name) in opts["projects"] and self.public_space.team in opts["teams"]
		)
		for k, s in self.spaces.items():
			if k != (VISIBILITY_GENERAL, VISIBILITY_PUBLIC):
				self.assertNotIn(str(s.name), opts["projects"])
		self.assertTrue(all(c == 0 for c in (*opts["projects"].values(), *opts["teams"].values())))

		frappe.db.set_value("GP Comment", self.comment.name, "modified", frappe.utils.now())
		frappe.db.set_value("GP Discussion", self.public_discussion.name, "title", "Renamed forum thread")
		r_res = self.anon("forumneedle reply")["results"]
		self.assertEqual(
			next(r for r in r_res if r["id"] == f"GP Comment:{self.comment.name}")["reference_title"],
			"Renamed forum thread",
		)
		title = """Tom & Jerry's "forumneedle" show"""
		post = fx.create_discussion(
			title, self.public_space, content=f"<p>{escape(title)}</p>", owner=self.member
		)
		self.index(post)
		esc = next(r for r in self.anon()["results"] if r["id"] == f"GP Discussion:{post.name}")
		for f in ("title", "content"):
			self.assertTrue("<mark>forumneedle</mark>" in esc[f] and '"' not in esc[f])
			self.assertIn(title, unescape(esc[f].replace("<mark>", "").replace("</mark>", "")))

		self.index(
			*(
				fx.create_discussion(
					f"forumneedle result {i}",
					self.public_space,
					content="forumneedle body",
					owner=self.member,
				)
				for i in range(MAX_PUBLIC_RESULTS + 5)
			)
		)
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as q:
			capped = self.anon()
		self.assertTrue(len(capped["results"]) == MAX_PUBLIC_RESULTS and q.call_count <= 6)

		priv.reload()
		priv.add_member(self.member.name)
		priv.save(ignore_permissions=True)
		with self.as_user(self.member):
			priv_res = search_sqlite(
				"forumneedle", filters={"owner": [self.member.name], "project": [str(priv.name)]}
			)
			big_res = search_sqlite("forumneedle", filters={"project": [str(self.public_space.name)] * 21})
		self.assertEqual(
			self.ids(priv_res),
			{f"GP Discussion:{self.discussions[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)].name}"},
		)
		self.assertIn(f"GP Discussion:{self.public_discussion.name}", self.ids(big_res))

	def test_live_revocations_fingerprints_and_legacy_indexes(self):
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		self.assertEqual(self.ids(self.anon()), {f"GP Discussion:{self.public_discussion.name}"})
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", None)
		for target in (self.public_space, frappe.get_doc("GP Team", self.public_space.team)):
			target.reload()
			target.archive()
			self.assertEqual(self.anon()["results"], [])
			target.unarchive()
			self.assertTrue(self.anon()["results"])
		self.public_space.reload()
		self.public_space.set_visibility(VISIBILITY_GENERAL)
		self.assertEqual(self.anon()["results"], [])
		self.public_space.set_visibility(VISIBILITY_PUBLIC)

		priv = self.spaces[(VISIBILITY_MEMBER_ACCESS, VISIBILITY_MEMBER_ACCESS)]
		frappe.db.set_value(
			"GP Discussion", self.public_discussion.name, {"project": priv.name, "team": priv.team}
		)
		self.assertEqual(self.anon()["results"], [])
		frappe.db.set_value(
			"GP Discussion",
			self.public_discussion.name,
			{"project": self.public_space.name, "team": self.public_space.team},
		)

		gs = self.spaces[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		gd = self.discussions[(VISIBILITY_GENERAL, VISIBILITY_GENERAL)]
		gc = fx.create_comment(gd, content="removedsecret reply", owner=self.member)
		frappe.db.set_value(
			"GP Discussion", gd.name, {"title": "removedsecret title", "content": "removedsecret body"}
		)
		gd.reload()
		self.index(gd, gc)
		for d in (gd, gc):
			frappe.db.set_value(d.doctype, d.name, "content", "replacementneedle public text")
		frappe.db.set_value("GP Discussion", gd.name, "title", "replacementneedle title")
		frappe.get_doc("GP Project", gs.name).set_visibility(VISIBILITY_PUBLIC)
		self.assertEqual(self.anon("removedsecret")["results"], [])
		for d in (gd, gc):
			d.reload()
		self.index(gd, gc)
		reindexed = self.anon("replacementneedle")
		self.assertEqual(self.ids(reindexed), {f"{d.doctype}:{d.name}" for d in (gd, gc)})
		self.assertNotIn("removedsecret", json.dumps(reindexed))

		self.search.drop_index()
		self.assertEqual(self.anon()["results"], [])
		legacy = {
			**self.search.schema,
			"metadata_fields": [f for f in self.search.schema["metadata_fields"] if f != "content_hash"],
		}
		with patch.object(self.search, "schema", legacy):
			self.search._ensure_fts_table()
		self.assertFalse(self.search.index_exists())
		self.assertEqual(self.anon()["results"], [])
		self.search.drop_index()
		self.search._ensure_fts_table()
		self.index(self.public_discussion)
		self.assertTrue(self.search.index_exists())
		self.assertEqual(self.ids(self.anon()), {f"GP Discussion:{self.public_discussion.name}"})
		frappe.db.delete("GP Discussion", {"name": self.public_discussion.name})
		self.assertEqual(self.anon()["results"], [])
