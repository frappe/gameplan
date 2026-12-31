"""Search: how results rank, how the index follows posts, and what each caller may find.

Every class here starts from an empty index made with `_ensure_fts_table()`, not from
`build_index()`, which walks every indexable document on the site. Only
`test_a_full_rebuild_indexes_posts_written_while_there_was_no_index` runs a real build.
"""

import json
import os
import sqlite3
from unittest.mock import patch

import frappe
from frappe.search.sqlite_search import update_doc_index
from frappe.tests import IntegrationTestCase

from gameplan.api import search_sqlite
from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussion
from gameplan.patches import drop_search_index_for_sort_columns
from gameplan.search_sqlite import GameplanSearch, GameplanSearchIndexMissingError, rebuild_index
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_page,
	create_space,
	create_task,
	drain_search_index_queue,
	grant_guest_access,
)
from gameplan.tests.search_isolation import IsolatedSearchIndex
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


class RankingSearch(GameplanSearch):
	INDEX_NAME = "test_gameplan_search_ranking.db"


class TestSearchRanking(IsolatedSearchIndex, IntegrationTestCase):
	"""The ranking corpus is exactly the documents each test indexes.

	GameplanSearch.INDEX_NAME is deliberately left alone, so the doc_event writes of every
	insert below stay no-ops against the suite's throwaway index instead of joining it.
	"""

	INDEX_NAME = RankingSearch.INDEX_NAME

	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.guard_real_search_index()
		self.search = RankingSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()
		self.space = create_space("Search Ranking Space", create_community("Search Ranking Team"))

	def discussion(self, title, content):
		return create_discussion(title, self.space, content=content)

	def comment(self, discussion, content):
		with patch(
			"gameplan.gameplan.doctype.gp_notification.gp_notification.GPNotification.clear_notifications"
		):
			return create_comment(discussion, content=content)

	def index(self, *docs):
		# Reloaded, so values written with frappe.db.set_value reach the index.
		self.search._index_documents(
			[self.search.prepare_document(frappe.get_doc(doc.doctype, doc.name)) for doc in docs]
		)

	def ranked_ids(self, query):
		return [result["id"] for result in self.search.search(query)["results"]]

	def test_title_matches_outrank_dense_body_and_reply_matches(self):
		cases = {}

		expected = self.discussion("Rankwise SQLite Relevance", "rankwise sqlite relevance appears once")
		noisy = self.discussion("Ranking Notes", "rankwise sqlite relevance " * 50)
		cases["exact title beats a noisy body"] = ("rankwise sqlite relevance", expected, [expected, noisy])

		demo = self.discussion("Demo Planning", "demotoken agenda")
		democracy = self.discussion("Democracy Planning", "demotoken agenda")
		# "demo" prefix-matches "democracy", but only the whole word earns the title boost.
		# Without the boost the two tie, and the one indexed first wins: that is not `demo`.
		cases["a whole title word beats a prefix of a longer one"] = ("demo", demo, [democracy, demo])

		parent = self.discussion("Parentanchor Roadmap", "parentanchor roadmap appears once")
		dense_reply = self.comment(parent, "parentanchor roadmap " * 60)
		cases["a discussion title beats its dense reply"] = (
			"parentanchor roadmap",
			parent,
			[parent, dense_reply],
		)

		page = create_page("Canonanchor Release Notes", self.space, content="canonanchor release notes")
		container = self.discussion("Comment Container", "container for noisy comments")
		page_noise = self.comment(container, "canonanchor release notes " * 80)
		cases["a page title beats a dense reply"] = (
			"canonanchor release notes",
			page,
			[page, container, page_noise],
		)

		self.index(*(doc for _, _, docs in cases.values() for doc in docs))
		for case, (query, winner, _) in cases.items():
			with self.subTest(case):
				ids = self.ranked_ids(query)
				self.assertGreater(len(ids), 1)
				self.assertEqual(ids[0], f"{winner.doctype}:{winner.name}")

	def test_a_large_corpus_orders_canonical_and_dense_matches_before_noise(self):
		exact = self.discussion("Corpusanchor Migration Plan", "corpusanchor migration plan " * 3)
		dense = self.discussion("Migration Notes", "corpusanchor migration plan " * 35)
		partial = self.discussion("Corpusanchor Update", "migration plan appears once")
		filler = [
			self.discussion(f"Corpusanchor Digest {index}", f"migration plan filler {index}")
			for index in range(30)
		]
		self.index(exact, dense, partial, *filler)

		self.assertEqual(
			self.ranked_ids("corpusanchor migration plan")[:3],
			[f"GP Discussion:{doc.name}" for doc in (exact, dense, partial)],
		)

	def test_recency_breaks_ties_between_comparable_matches(self):
		cases = {
			"a lighter but recent body match beats a dense old one": (
				"rankwise sqlite relevance",
				self.discussion("Ranking Handbook", "rankwise sqlite relevance " * 30),
				self.discussion("SQLite weekly note", "rankwise sqlite relevance appears once"),
			),
			"identical matches order by last post": (
				"recencyanchor",
				self.discussion("Recency Anchor", "recencyanchor appears once"),
				self.discussion("Recency Anchor", "recencyanchor appears once"),
			),
		}
		for _, old, recent in cases.values():
			frappe.db.set_value(
				"GP Discussion", old.name, "last_post_at", "2021-01-01 00:00:00", update_modified=False
			)
			frappe.db.set_value(
				"GP Discussion", recent.name, "last_post_at", frappe.utils.now(), update_modified=False
			)
		self.index(*(doc for _, old, recent in cases.values() for doc in (old, recent)))

		for case, (query, _, recent) in cases.items():
			with self.subTest(case):
				results = self.search.search(query)["results"]
				self.assertGreater(len(results), 1)
				self.assertEqual(results[0]["id"], f"GP Discussion:{recent.name}")
				self.assertGreater(results[0]["score"], results[1]["score"])


class TestSearchIndexLifecycle(IsolatedSearchIndex, GameplanTestCase):
	INDEX_NAME = "test_gameplan_search_hooks.db"

	def setUp(self):
		super().setUp()
		# Must happen before the first indexable document: the doc_event hook builds a
		# fresh GameplanSearch, which resolves db_path from INDEX_NAME at construction.
		self.isolate_search_index()
		self.community = create_community(
			"Search Index Lifecycle Community",
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		self.space = self.private_space("Search Index Lifecycle Space", self.member, self.second_member)
		# Only `self.member` belongs to this one, so `self.second_member` cannot see it.
		self.hidden_space = self.private_space("Search Hidden Space", self.member)
		self.search = GameplanSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()

	def private_space(self, title, *members):
		return create_space(title, self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=members)

	def discussion(self, title, content="", space=None):
		return create_discussion(title, space or self.space, content=content)

	def task_comment(self, task, content="A reply"):
		return frappe.get_doc(
			doctype="GP Comment", reference_doctype="GP Task", reference_name=task.name, content=content
		).insert(ignore_permissions=True)

	def queued_ids(self):
		"""Doc ids waiting in the develop-only index queue, or None on version-16.

		``read_only=True`` is load-bearing: every other mode of ``SQLiteSearch.sql`` returns
		a cursor whose connection it has already closed in a ``finally``, so iterating the
		result raises ``ProgrammingError``. Only the read-only path fetches before closing.
		"""
		if not self.search._table_exists("search_index_queue"):
			return None
		rows = self.search.sql("SELECT doc_id FROM search_index_queue", read_only=True)
		return {row["doc_id"] for row in rows}

	def assert_hook_indexed_or_queued(self, doc, query):
		doc_id = f"{doc.doctype}:{doc.name}"
		queued_ids = self.queued_ids()
		if queued_ids is None:
			self.assertIn(doc_id, self.result_ids(self.member, query))
		else:
			self.assertIn(doc_id, queued_ids)

	def search_as(self, user, query, filters=None, sort_by=None):
		with self.as_user(user):
			return search_sqlite(
				query,
				filters=json.dumps(filters) if filters is not None else None,
				sort_by=sort_by,
			)["results"]

	def result_ids(self, user, query, filters=None, sort_by=None):
		return [result["id"] for result in self.search_as(user, query, filters, sort_by)]

	def discussion_ids(self, user, query, filters=None, sort_by=None):
		results = self.search_as(user, query, filters, sort_by)
		return [result["id"] for result in results if result["doctype"] == "GP Discussion"]

	def in_space(self, space):
		return {"project": [str(space.name)]}

	def test_saving_and_deleting_posts_keeps_the_index_in_step(self):
		discussion = self.discussion("Hook coverage", "oldhookneedle before the edit")
		self.assert_hook_indexed_or_queued(discussion, "oldhookneedle")
		drain_search_index_queue()
		doc_id = f"GP Discussion:{discussion.name}"
		self.assertEqual(self.result_ids(self.member, "oldhookneedle"), [doc_id])

		discussion.content = "newhookneedle in the saved revision"
		discussion.save(ignore_permissions=True)
		self.assert_hook_indexed_or_queued(discussion, "newhookneedle")
		drain_search_index_queue()
		self.assertEqual(self.result_ids(self.member, "oldhookneedle"), [])
		self.assertEqual(self.result_ids(self.member, "newhookneedle"), [doc_id])

		tagged = self.discussion(
			"Incrementally tagged",
			"<p>incrementaltagneedle</p>"
			'<span class="tag-item" data-tag-label="incremental">#incremental</span>',
		)
		reply = create_comment(discussion, content="commenthookneedle on a discussion", owner=self.member)
		task = create_task("Fix the login page", self.space)
		task_reply = self.task_comment(task, "commenthookneedle on a task")
		self.assert_hook_indexed_or_queued(reply, "commenthookneedle")
		drain_search_index_queue()

		self.assertEqual(
			self.result_ids(self.member, "incrementaltagneedle", {"tags": ["incremental"]}),
			[f"GP Discussion:{tagged.name}"],
		)
		# A reply is indexed under its post's space and community, and carries its title.
		replies = self.search_as(
			self.member,
			"commenthookneedle",
			{"project": [self.space.name], "team": [self.community.name]},
		)
		self.assertEqual(
			{(row["id"], row["reference_doctype"], row.get("reference_title")) for row in replies},
			{
				(f"GP Comment:{reply.name}", "GP Discussion", "Hook coverage"),
				(f"GP Comment:{task_reply.name}", "GP Task", "Fix the login page"),
			},
		)

		discussion.delete(ignore_permissions=True)
		self.assertEqual(self.result_ids(self.member, "newhookneedle"), [])
		queued_ids = self.queued_ids()
		if queued_ids is not None:
			self.assertNotIn(doc_id, queued_ids)

	def test_moving_a_post_moves_its_replies_to_the_new_space_in_the_index(self):
		target = self.private_space("Search Move Target Space", self.member, self.second_member)
		discussion = self.discussion("Moving thread")
		discussion_reply = create_comment(discussion, content="movedreplyneedle", owner=self.member)
		task = create_task("Moving task", self.space)
		task_reply = self.task_comment(task, "movedreplyneedle")
		drain_search_index_queue()

		move_discussion(frappe.get_doc("GP Discussion", discussion.name), target.name)
		task = frappe.get_doc("GP Task", task.name)
		task.project = target.name
		task.save(ignore_permissions=True)
		drain_search_index_queue()

		self.assertEqual(
			set(self.result_ids(self.member, "movedreplyneedle", self.in_space(target))),
			{f"GP Comment:{discussion_reply.name}", f"GP Comment:{task_reply.name}"},
		)
		self.assertEqual(self.result_ids(self.member, "movedreplyneedle", self.in_space(self.space)), [])

	def test_merging_a_space_keeps_its_posts_findable(self):
		source = create_space("Search Merge Source Space", create_community("Search Merge Team"))
		discussion = self.discussion("Merged thread", "mergedneedle", space=source)
		reply = create_comment(discussion, content="mergedneedle", owner=self.member)
		task_reply = self.task_comment(create_task("Merged task", source), "mergedneedle")
		page = create_page("Merged page", source, content="mergedneedle")
		other = self.discussion("Unmerged thread", "mergedneedle", space=self.hidden_space)
		drain_search_index_queue()

		frappe.get_doc("GP Project", source.name).merge_with_project(self.space.name)

		merged_ids = {f"{doc.doctype}:{doc.name}" for doc in (discussion, reply, task_reply, page)}
		other_id = f"GP Discussion:{other.name}"
		for filters, expected in (
			(self.in_space(self.space), merged_ids),
			(self.in_space(self.hidden_space), {other_id}),
			({"team": [self.community.name]}, merged_ids | {other_id}),
		):
			with self.subTest(filters=filters):
				self.assertEqual(set(self.result_ids(self.member, "mergedneedle", filters)), expected)

	def test_filters_never_widen_what_a_caller_can_find(self):
		other_space = create_space("Other Search Space", self.community)
		visible = self.discussion("Visible result", "filterneedle in the shared space")
		elsewhere = self.discussion("Elsewhere", "filterneedle in another space", space=other_space)
		self.discussion("Hidden result", "filterneedle in a private space", space=self.hidden_space)
		grant_guest_access(self.guest, self.space)
		drain_search_index_queue()
		visible_id = f"GP Discussion:{visible.name}"
		both_spaces = {"project": [str(self.space.name), str(self.hidden_space.name)]}

		self.assertEqual(
			self.result_ids(self.member, "filterneedle", self.in_space(self.space)), [visible_id]
		)
		self.assertIn(f"GP Discussion:{elsewhere.name}", self.result_ids(self.second_member, "filterneedle"))
		for user in (self.second_member, self.guest):
			with self.subTest(user=user.name):
				self.assertEqual(self.result_ids(user, "filterneedle", self.in_space(self.hidden_space)), [])
				self.assertEqual(self.result_ids(user, "filterneedle", both_spaces), [visible_id])
		self.assertEqual(self.result_ids(self.guest, "filterneedle", self.in_space(other_space)), [])

		# Only the fields the search page uses are filters, and a crafted key is refused
		# rather than spliced into the query.
		self.assertEqual(
			self.result_ids(
				self.member, "filterneedle", {**self.in_space(self.space), "owner": ["Administrator"]}
			),
			[visible_id],
		)
		crafted = {"doctype IN ('GP Discussion') OR 1=1 OR doctype": ["GP Discussion"]}
		for filters in ({"reference_name": [visible.name]}, crafted):
			for query in ("", "filterneedle"):
				with self.subTest(filters=filters, query=query), self.assertRaises(frappe.ValidationError):
					self.search_as(self.second_member, query, filters)

	def test_browsing_without_a_query_lists_visible_posts_by_activity(self):
		revived = self.discussion("Revived thread", "Posted first, replied to last")
		newer = self.discussion("Newer thread", "Posted second")
		long_post = self.discussion("Long thread", "<p>" + "lengthy words " * 500 + "</p>")
		hidden = self.discussion("Private browsable", "Never browsable", space=self.hidden_space)
		create_comment(revived, content="A late reply", owner=self.member)
		drain_search_index_queue()
		revived_id, newer_id = f"GP Discussion:{revived.name}", f"GP Discussion:{newer.name}"

		self.assertEqual(self.search_as(self.member, ""), [], "no query, filter or sort finds nothing")

		results = self.search_as(self.member, "", self.in_space(self.space))
		ids = [row["id"] for row in results if row["doctype"] == "GP Discussion"]
		self.assertLess(ids.index(revived_id), ids.index(newer_id), "freshest activity leads")
		preview = next(row for row in results if row["id"] == f"GP Discussion:{long_post.name}")["content"]
		self.assertTrue(preview.startswith("lengthy words"))
		self.assertLessEqual(len(preview), 300)

		by_creation = self.discussion_ids(self.member, "", self.in_space(self.space), "creation desc")
		self.assertLess(by_creation.index(newer_id), by_creation.index(revived_id))

		by_replies = self.discussion_ids(self.member, "", sort_by="comments_count desc")
		self.assertLess(by_replies.index(revived_id), by_replies.index(newer_id), "a sort alone browses")

		self.assertNotIn(
			f"GP Discussion:{hidden.name}",
			self.discussion_ids(self.second_member, "", {"doctype": ["GP Discussion"]}),
		)

	def test_sorting_matches_by_replies_or_time(self):
		quiet = self.discussion("Quiet sort thread", "sortneedle drew no replies")
		busy = self.discussion("Busy sort thread", "sortneedle drew the most replies")
		middling = self.discussion("Middling sort thread", "sortneedle drew one reply")
		for _ in range(3):
			create_comment(busy, content="A reply", owner=self.member)
		create_comment(middling, content="A reply", owner=self.member)
		quiet_task, busy_task = (
			frappe.get_doc(
				doctype="GP Task",
				title=f"{label} task",
				description="tasksortneedle",
				project=self.space.name,
			).insert(ignore_permissions=True)
			for label in ("Quiet", "Busy")
		)
		for _ in range(2):
			self.task_comment(busy_task)
		drain_search_index_queue()

		self.assertEqual(
			self.discussion_ids(self.member, "sortneedle", sort_by="comments_count desc"),
			[f"GP Discussion:{doc.name}" for doc in (busy, middling, quiet)],
		)
		self.assertEqual(
			[
				row["id"]
				for row in self.search_as(self.member, "tasksortneedle", sort_by="comments_count desc")
				if row["doctype"] == "GP Task"
			],
			[f"GP Task:{busy_task.name}", f"GP Task:{quiet_task.name}"],
		)
		self.assertEqual(
			set(self.result_ids(self.member, "sortneedle", sort_by="owner; drop table")),
			{f"GP Discussion:{doc.name}" for doc in (quiet, busy, middling)},
			"an unknown sort falls back to relevance",
		)

		strong = self.discussion("Daybreakneedle planning", "daybreakneedle is the whole topic here")
		weak = self.discussion(
			"Weekly sync notes", "a long update that mentions daybreakneedle once among many other words"
		)
		strong_id, weak_id = f"GP Discussion:{strong.name}", f"GP Discussion:{weak.name}"

		def by_time(strong_time, weak_time, sort_by):
			for doc, value in ((strong, strong_time), (weak, weak_time)):
				frappe.db.set_value("GP Discussion", doc.name, "last_post_at", value, update_modified=False)
				update_doc_index(frappe.get_doc("GP Discussion", doc.name))
			drain_search_index_queue()
			return self.discussion_ids(self.member, "daybreakneedle", sort_by=sort_by)

		# Same day, the weaker match is newer: time wins over relevance.
		early, late = "2024-05-01 10:00:00", "2024-05-01 11:00:00"
		self.assertEqual(by_time(early, late, "last_post_at desc"), [weak_id, strong_id])
		self.assertEqual(by_time(early, late, "last_post_at asc"), [strong_id, weak_id])
		# Same timestamp: the stronger match comes first in both directions.
		for sort_by in ("last_post_at desc", "last_post_at asc"):
			with self.subTest(sort_by=sort_by):
				self.assertEqual(by_time(early, early, sort_by), [strong_id, weak_id])

	def test_every_search_mode_escapes_indexed_markup(self):
		payload = "&lt;img src=x onerror=alert(1)&gt;"
		discussion = self.discussion(f"xssneedle {payload}", f"<p>xssneedle {payload}</p>")
		drain_search_index_queue()
		doc_id = f"GP Discussion:{discussion.name}"

		browsed = self.search_as(self.member, "", self.in_space(self.space))
		relevance_match = self.search_as(self.member, "xssneedle")
		sorted_match = self.search_as(self.member, "xssneedle", sort_by="last_post_at desc")

		for results in (browsed, relevance_match, sorted_match):
			result = next(result for result in results if result["id"] == doc_id)
			for field in ("title", "content"):
				self.assertNotIn("<img", result[field])
				self.assertIn(payload, result[field])
				if results is not browsed:
					self.assertIn("<mark>xssneedle</mark>", result[field])

	def test_a_dropped_or_outdated_index_raises_the_error_the_ui_handles(self):
		# The sort-columns patch drops the index and any unfinished build.
		temp_db_path = self.search._get_db_path(is_temp=True)
		self.create_fts_table(temp_db_path)
		drop_search_index_for_sort_columns.execute()
		self.assertFalse(os.path.exists(self.search.db_path))
		self.assertFalse(os.path.exists(temp_db_path))
		with self.assertRaises(GameplanSearchIndexMissingError):
			self.search_as(self.member, "anything")

		# An index that lacks any current column counts as missing, so the after-migrate
		# and scheduled jobs rebuild it instead of searching a stale schema.
		columns = ["doc_id", *self.search.schema["text_fields"], *self.search.schema["metadata_fields"]]
		for missing in ("content_hash", "comments_count"):
			with self.subTest(missing=missing):
				self.search.drop_index()
				self.create_fts_table(self.search.db_path, [c for c in columns if c != missing])
				self.assertFalse(self.search.index_exists())
				with self.assertRaises(GameplanSearchIndexMissingError):
					self.search_as(self.member, "anything")

	def create_fts_table(self, path, columns=("doc_id", "title", "content")):
		connection = sqlite3.connect(path)
		connection.execute(f"CREATE VIRTUAL TABLE search_fts USING fts5({', '.join(columns)})")
		connection.close()

	def test_a_full_rebuild_indexes_posts_written_while_there_was_no_index(self):
		self.search.drop_index()
		discussion = self.discussion(
			"Multiple tag search result",
			"<p>multitagneedle belongs to two tags.</p>"
			'<span class="tag-item" data-tag-label="launch">#launch</span>'
			'<span class="tag-item" data-tag-label="planning">#planning</span>',
		)
		self.assertFalse(self.search.index_exists(), "the hook must not create an index")

		# Narrowed to this discussion, so the build does not walk the whole site.
		config = {**GameplanSearch.INDEXABLE_DOCTYPES["GP Discussion"], "filters": {"name": discussion.name}}
		with patch.object(GameplanSearch, "INDEXABLE_DOCTYPES", {"GP Discussion": config}):
			GameplanSearch().build_index()

		for tag in ("launch", "planning"):
			with self.subTest(tag=tag):
				self.assertEqual(
					self.result_ids(self.member, "multitagneedle", {"tags": [tag]}),
					[f"GP Discussion:{discussion.name}"],
				)

		# A raw delete skips doc hooks; rebuild_index must drop the stale row too.
		frappe.db.delete("GP Discussion", discussion.name)
		with patch.object(GameplanSearch, "INDEXABLE_DOCTYPES", {"GP Discussion": config}):
			rebuild_index()
		self.assertEqual(self.result_ids(self.member, "multitagneedle"), [])
