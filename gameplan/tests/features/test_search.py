import json
import os
import sqlite3
from unittest.mock import patch

import frappe
from frappe.search.sqlite_search import update_doc_index
from frappe.tests.utils import FrappeTestCase

from gameplan.api import search_sqlite
from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussion
from gameplan.patches import drop_search_index_for_sort_columns
from gameplan.search_sqlite import GameplanSearch, GameplanSearchIndexMissingError
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_space,
	create_task,
	drain_search_index_queue,
	grant_guest_access,
)
from gameplan.tests.search_isolation import IsolatedSearchIndex
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS


class TestableGameplanSearch(GameplanSearch):
	INDEX_NAME = "test_gameplan_search.db"

	def _load_all_tags(self):
		self._tags_cache = {}

	def get_documents_paginated(
		self, doctype, limit=1000, last_indexed_modified=None, last_indexed_name=None
	):
		if last_indexed_name:
			return []

		docnames = frappe.flags.gameplan_search_test_docnames.get(doctype, [])
		if not docnames:
			return []

		config = self.doc_configs.get(doctype)
		filters = config.get("filters", {}).copy()
		filters["name"] = ("in", docnames)
		fields = config["fields"].copy()
		for field in ["creation", "modified", "name"]:
			if field not in fields:
				fields.append(field)

		docs = frappe.qb.get_query(
			doctype,
			fields=fields,
			filters=filters,
			order_by="creation ASC, name ASC",
			limit=limit,
		).run(as_dict=True)

		for doc in docs:
			doc.doctype = doctype
		return docs


class TestSearchRanking(IsolatedSearchIndex, FrappeTestCase):
	# The corpus is controlled explicitly through TestableGameplanSearch, so
	# GameplanSearch.INDEX_NAME is deliberately NOT patched to this file: incidental
	# doc_event writes must stay no-ops against the package-level throwaway index
	# rather than leak into the ranking corpus.
	INDEX_NAME = TestableGameplanSearch.INDEX_NAME

	def setUp(self):
		frappe.set_user("Administrator")
		self.guard_real_search_index()
		frappe.flags.gameplan_search_test_docnames = {
			"GP Discussion": [],
			"GP Task": [],
			"GP Page": [],
			"GP Comment": [],
		}
		self.search = TestableGameplanSearch()
		self.search.drop_index()
		# Create an owned public space rather than relying on ambient data — a fresh
		# CI site has no GP Project, which made setUp raise IndexError.
		team = create_community("Search Ranking Team")
		self.project = create_space("Search Ranking Space", team.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_ranking_corpus_lives_in_an_isolated_database(self):
		self.assert_uses_isolated_index(self.search)

	def search_results(self, query):
		self.search.build_index()
		return self.search.search(query)["results"]

	def create_discussion(self, title, content):
		discussion = frappe.get_doc(
			doctype="GP Discussion",
			title=title,
			project=self.project.name,
			content=content,
		).insert(ignore_permissions=True)
		self.track_doc(discussion)
		return discussion

	def create_page(self, title, content):
		page = frappe.get_doc(
			doctype="GP Page",
			title=title,
			project=self.project.name,
			content=content,
		).insert(ignore_permissions=True)
		self.track_doc(page)
		return page

	def create_comment(self, discussion, content):
		with patch(
			"gameplan.gameplan.doctype.gp_notification.gp_notification.GPNotification.clear_notifications"
		):
			comment = frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=discussion.name,
				content=content,
			).insert(ignore_permissions=True)
		self.track_doc(comment)
		return comment

	def track_doc(self, doc):
		frappe.flags.gameplan_search_test_docnames[doc.doctype].append(doc.name)

	def test_recency_breaks_close_body_match_ties(self):
		old = self.create_discussion(
			"Ranking Handbook",
			"rankwise sqlite relevance " * 30,
		)
		recent = self.create_discussion(
			"SQLite weekly note",
			"rankwise sqlite relevance appears once",
		)
		frappe.db.set_value(
			"GP Discussion",
			old.name,
			"last_post_at",
			"2021-01-01 00:00:00",
			update_modified=False,
		)
		frappe.db.set_value(
			"GP Discussion",
			recent.name,
			"last_post_at",
			frappe.utils.now(),
			update_modified=False,
		)

		results = self.search_results("rankwise sqlite relevance")

		self.assertGreater(len(results), 1)
		self.assertEqual(results[0]["id"], f"GP Discussion:{recent.name}")

	def test_recency_boost_applies_to_indexed_sqlite_rows(self):
		old = self.create_discussion(
			"Recency Anchor",
			"recencyanchor appears once",
		)
		recent = self.create_discussion(
			"Recency Anchor",
			"recencyanchor appears once",
		)
		frappe.db.set_value(
			"GP Discussion",
			old.name,
			"last_post_at",
			"2021-01-01 00:00:00",
			update_modified=False,
		)
		frappe.db.set_value(
			"GP Discussion",
			recent.name,
			"last_post_at",
			frappe.utils.now(),
			update_modified=False,
		)

		results = self.search_results("recencyanchor")

		self.assertGreater(len(results), 1)
		self.assertEqual(results[0]["id"], f"GP Discussion:{recent.name}")
		self.assertGreater(results[0]["score"], results[1]["score"])

	def test_exact_title_match_beats_noisy_body_match(self):
		expected = self.create_discussion(
			"Rankwise SQLite Relevance",
			"rankwise sqlite relevance appears once",
		)
		self.create_discussion(
			"Ranking Notes",
			"rankwise sqlite relevance " * 50,
		)

		results = self.search_results("rankwise sqlite relevance")

		self.assertGreater(len(results), 1)
		self.assertEqual(results[0]["id"], f"GP Discussion:{expected.name}")

	def test_title_boost_prefers_demo_token_over_democracy_prefix(self):
		self.assertEqual(
			self.search._get_title_boost({"original_title": "Demo Planning"}, "demo", ["demo"]),
			3.0,
		)
		self.assertEqual(
			self.search._get_title_boost({"original_title": "Democracy Planning"}, "demo", ["demo"]),
			1.0,
		)

	def test_parent_discussion_title_beats_dense_child_comment(self):
		discussion = self.create_discussion(
			"Parentanchor Roadmap",
			"parentanchor roadmap appears once",
		)
		self.create_comment(discussion, "parentanchor roadmap " * 60)

		results = self.search_results("parentanchor roadmap")

		self.assertGreater(len(results), 1)
		self.assertEqual(results[0]["id"], f"GP Discussion:{discussion.name}")

	def test_exact_page_title_beats_dense_comment_match(self):
		page = self.create_page("Canonanchor Release Notes", "canonanchor release notes")
		discussion = self.create_discussion(
			"Comment Container",
			"container for noisy comments",
		)
		self.create_comment(discussion, "canonanchor release notes " * 80)

		results = self.search_results("canonanchor release notes")

		self.assertGreater(len(results), 1)
		self.assertEqual(results[0]["id"], f"GP Page:{page.name}")

	def test_large_corpus_orders_canonical_and_dense_matches_before_noise(self):
		exact = self.create_discussion(
			"Corpusanchor Migration Plan",
			"corpusanchor migration plan " * 3,
		)
		dense = self.create_discussion(
			"Migration Notes",
			"corpusanchor migration plan " * 35,
		)
		partial = self.create_discussion(
			"Corpusanchor Update",
			"migration plan appears once",
		)
		for index in range(30):
			self.create_discussion(
				f"Corpusanchor Digest {index}",
				f"migration plan filler {index}",
			)

		results = self.search_results("corpusanchor migration plan")
		top_ids = [result["id"] for result in results[:3]]

		self.assertEqual(
			top_ids,
			[
				f"GP Discussion:{exact.name}",
				f"GP Discussion:{dense.name}",
				f"GP Discussion:{partial.name}",
			],
		)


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
		self.space = create_space(
			"Search Index Lifecycle Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		self.search = GameplanSearch()
		self.search.drop_index()
		self.search.build_index()

	def create_discussion(self, title, content, space=None):
		return frappe.get_doc(
			doctype="GP Discussion",
			title=title,
			project=(space or self.space).name,
			content=content,
		).insert(ignore_permissions=True)

	def result_ids(self, query):
		return {result["id"] for result in self.search.search(query)["results"]}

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
			self.assertIn(doc_id, self.result_ids(query))
		else:
			self.assertIn(doc_id, queued_ids)

	def search_as(self, user, query, filters=None, sort_by=None):
		with self.as_user(user):
			return search_sqlite(
				query,
				filters=json.dumps(filters) if filters is not None else None,
				sort_by=sort_by,
			)["results"]

	def discussion_ids(self, results):
		return [result["id"] for result in results if result["doctype"] == "GP Discussion"]

	def test_index_lifecycle_uses_an_isolated_database(self):
		self.assert_uses_isolated_index(self.search)

	def test_content_is_indexed_on_create(self):
		discussion = self.create_discussion(
			"Create hook coverage",
			"createhookneedle appears only after the index already exists",
		)

		self.assert_hook_indexed_or_queued(discussion, "createhookneedle")
		drain_search_index_queue()
		self.assertIn(f"GP Discussion:{discussion.name}", self.result_ids("createhookneedle"))

	def test_content_is_reindexed_on_update(self):
		discussion = self.create_discussion(
			"Update hook coverage",
			"oldhookneedle is replaced when the discussion changes",
		)
		drain_search_index_queue()
		self.assertIn(f"GP Discussion:{discussion.name}", self.result_ids("oldhookneedle"))

		discussion.content = "newhookneedle appears only in the saved revision"
		discussion.save(ignore_permissions=True)

		self.assert_hook_indexed_or_queued(discussion, "newhookneedle")
		drain_search_index_queue()
		self.assertNotIn(f"GP Discussion:{discussion.name}", self.result_ids("oldhookneedle"))
		self.assertIn(f"GP Discussion:{discussion.name}", self.result_ids("newhookneedle"))

	def test_content_is_removed_from_index_on_delete(self):
		discussion = self.create_discussion(
			"Delete hook coverage",
			"deletehookneedle disappears with the discussion",
		)
		drain_search_index_queue()
		self.assertIn(f"GP Discussion:{discussion.name}", self.result_ids("deletehookneedle"))

		discussion.delete(ignore_permissions=True)

		self.assertNotIn(f"GP Discussion:{discussion.name}", self.result_ids("deletehookneedle"))
		queued_ids = self.queued_ids()
		if queued_ids is not None:
			self.assertNotIn(f"GP Discussion:{discussion.name}", queued_ids)

	def test_space_filter_narrows_accessible_results(self):
		other_space = create_space("Other Search Space", self.space.team)
		expected = self.create_discussion(
			"Filtered search result",
			"spacefilterneedle in the selected space",
		)
		self.create_discussion(
			"Other search result",
			"spacefilterneedle in another accessible space",
			space=other_space,
		)
		drain_search_index_queue()

		results = self.search.search(
			"spacefilterneedle",
			filters={"project": [self.space.name]},
		)["results"]

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{expected.name}"])

	def test_inaccessible_space_filter_returns_no_results(self):
		inaccessible_space = create_space(
			"Inaccessible Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.create_discussion(
			"Private filtered result",
			"privatefilterneedle must not leak through a requested space",
			space=inaccessible_space,
		)
		drain_search_index_queue()

		results = self.search_as(
			self.second_member,
			"privatefilterneedle",
			filters={"project": [str(inaccessible_space.name)]},
		)

		self.assertEqual(results, [])

	def test_mixed_space_filter_returns_only_accessible_results(self):
		inaccessible_space = create_space(
			"Mixed Inaccessible Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		expected = self.create_discussion(
			"Accessible mixed result",
			"mixedfilterneedle in an accessible space",
		)
		self.create_discussion(
			"Inaccessible mixed result",
			"mixedfilterneedle in a space the caller cannot access",
			space=inaccessible_space,
		)
		drain_search_index_queue()

		results = self.search_as(
			self.second_member,
			"mixedfilterneedle",
			filters={"project": [str(self.space.name), str(inaccessible_space.name)]},
		)

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{expected.name}"])

	def test_guest_space_filter_is_limited_to_granted_spaces(self):
		grant_guest_access(self.guest, self.space)
		inaccessible_space = create_space(
			"Guest Inaccessible Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		expected = self.create_discussion(
			"Granted guest result",
			"guestfilterneedle in the granted space",
		)
		self.create_discussion(
			"Ungranted guest result",
			"guestfilterneedle in an ungranted space",
			space=inaccessible_space,
		)
		drain_search_index_queue()

		results = self.search_as(
			self.guest,
			"guestfilterneedle",
			filters={"project": [str(self.space.name), str(inaccessible_space.name)]},
		)

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{expected.name}"])

	def test_empty_permission_intersection_blocks_all_matching_documents(self):
		inaccessible_space = create_space(
			"Empty Intersection Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.create_discussion(
			"Accessible empty-intersection result",
			"emptyintersectionneedle in an accessible space",
		)
		self.create_discussion(
			"Inaccessible empty-intersection result",
			"emptyintersectionneedle in the requested inaccessible space",
			space=inaccessible_space,
		)
		drain_search_index_queue()

		results = self.search_as(
			self.second_member,
			"emptyintersectionneedle",
			filters={"project": [str(inaccessible_space.name)]},
		)

		self.assertEqual(results, [])

	def test_tag_filter_matches_a_discussion_with_multiple_tags(self):
		discussion = self.create_discussion(
			"Multiple tag search result",
			"<p>multitagneedle belongs to two tags.</p>"
			'<span class="tag-item" data-tag-label="launch">#launch</span>'
			'<span class="tag-item" data-tag-label="planning">#planning</span>',
		)
		self.search.build_index()

		results = self.search_as(
			self.member,
			"multitagneedle",
			filters={"tags": ["launch"]},
		)

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{discussion.name}"])

	def test_tagged_discussion_is_searchable_after_incremental_indexing(self):
		discussion = self.create_discussion(
			"Incrementally tagged search result",
			"<p>incrementaltagneedle is indexed after the bulk build.</p>"
			'<span class="tag-item" data-tag-label="incremental">#incremental</span>',
		)

		self.assert_hook_indexed_or_queued(discussion, "incrementaltagneedle")
		drain_search_index_queue()
		results = self.search_as(
			self.member,
			"incrementaltagneedle",
			filters={"tags": ["incremental"]},
		)

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{discussion.name}"])

	def test_comment_hook_indexes_its_space_and_community(self):
		discussion = self.create_discussion(
			"Comment hook parent",
			"A parent for comment index coverage",
		)
		comment = create_comment(
			discussion,
			content="commenthookneedle resolves its parent space and community",
			owner=self.member,
		)

		self.assert_hook_indexed_or_queued(comment, "commenthookneedle")
		drain_search_index_queue()
		results = self.search_as(
			self.member,
			"commenthookneedle",
			filters={"project": [self.space.name], "team": [self.community.name]},
		)

		self.assertEqual([result["id"] for result in results], [f"GP Comment:{comment.name}"])

	def test_most_discussed_sort_orders_matches_by_reply_count(self):
		quiet = self.create_discussion("Quiet sort thread", "sortneedle drew no replies")
		busy = self.create_discussion("Busy sort thread", "sortneedle drew the most replies")
		middling = self.create_discussion("Middling sort thread", "sortneedle drew one reply")
		for _ in range(3):
			create_comment(busy, content="A reply", owner=self.member)
		create_comment(middling, content="A reply", owner=self.member)
		drain_search_index_queue()

		results = self.search_as(self.member, "sortneedle", sort_by="comments_count desc")

		self.assertEqual(
			self.discussion_ids(results),
			[
				f"GP Discussion:{busy.name}",
				f"GP Discussion:{middling.name}",
				f"GP Discussion:{quiet.name}",
			],
		)

	def test_most_discussed_sort_orders_tasks_by_comment_count(self):
		quiet, busy = (
			frappe.get_doc(
				doctype="GP Task",
				title=f"{label} task",
				description="tasksortneedle",
				project=self.space.name,
			).insert(ignore_permissions=True)
			for label in ("Quiet", "Busy")
		)
		drain_search_index_queue()
		for _ in range(2):
			frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Task",
				reference_name=busy.name,
				content="A reply",
			).insert(ignore_permissions=True)
		drain_search_index_queue()

		results = self.search_as(self.member, "tasksortneedle", sort_by="comments_count desc")

		self.assertEqual(
			[result["id"] for result in results if result["doctype"] == "GP Task"],
			[f"GP Task:{busy.name}", f"GP Task:{quiet.name}"],
		)

	def test_filters_alone_return_results_without_a_query(self):
		discussion = self.create_discussion(
			"Browsable thread",
			"This thread is reachable from the filter row alone",
		)
		drain_search_index_queue()

		results = self.search_as(self.member, "", filters={"project": [self.space.name]})

		self.assertIn(f"GP Discussion:{discussion.name}", self.discussion_ids(results))

	def test_filters_alone_lead_with_the_freshest_activity(self):
		revived = self.create_discussion("Revived thread", "An old thread that gets a late reply")
		newer = self.create_discussion("Newer thread", "Posted after the older thread")
		create_comment(revived, content="A late reply", owner=self.member)
		drain_search_index_queue()

		ids = self.discussion_ids(self.search_as(self.member, "", filters={"project": [self.space.name]}))

		self.assertLess(ids.index(f"GP Discussion:{revived.name}"), ids.index(f"GP Discussion:{newer.name}"))

	def test_filters_alone_sort_by_when_the_thread_was_posted(self):
		revived = self.create_discussion("Revived creation thread", "Posted first, replied to last")
		newer = self.create_discussion("Newer creation thread", "Posted second")
		create_comment(revived, content="A late reply", owner=self.member)
		drain_search_index_queue()

		ids = self.discussion_ids(
			self.search_as(
				self.member,
				"",
				filters={"project": [self.space.name]},
				sort_by="creation desc",
			)
		)

		self.assertLess(ids.index(f"GP Discussion:{newer.name}"), ids.index(f"GP Discussion:{revived.name}"))

	def test_filters_alone_exclude_an_inaccessible_space(self):
		inaccessible_space = create_space(
			"Browse Inaccessible Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		hidden = self.create_discussion(
			"Private browsable result",
			"This thread must not appear in an unfiltered browse",
			space=inaccessible_space,
		)
		drain_search_index_queue()

		results = self.search_as(self.second_member, "", filters={"doctype": ["GP Discussion"]})

		self.assertNotIn(f"GP Discussion:{hidden.name}", self.discussion_ids(results))

	def test_crafted_filter_name_cannot_bypass_space_access(self):
		inaccessible_space = create_space(
			"Injection Inaccessible Search Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.create_discussion(
			"Injectionneedle private result",
			"injectionneedle must stay inside its private space",
			space=inaccessible_space,
		)
		drain_search_index_queue()
		crafted = {"doctype IN ('GP Discussion') OR 1=1 OR doctype": ["GP Discussion"]}

		for query in ("", "injectionneedle"):
			with self.assertRaises(frappe.ValidationError):
				self.search_as(self.second_member, query, filters=crafted)

	def test_search_without_a_query_or_filters_returns_nothing(self):
		self.create_discussion("Unasked-for thread", "Nothing has been searched for yet")
		drain_search_index_queue()

		self.assertEqual(self.search_as(self.member, ""), [])

	def test_a_sort_alone_lists_every_visible_post_in_that_order(self):
		quiet = self.create_discussion("Quiet browse thread", "No replies here")
		busy = self.create_discussion("Busy browse thread", "Most replies here")
		create_comment(busy, content="A reply", owner=self.member)
		drain_search_index_queue()

		ids = self.discussion_ids(self.search_as(self.member, "", sort_by="comments_count desc"))

		self.assertLess(ids.index(f"GP Discussion:{busy.name}"), ids.index(f"GP Discussion:{quiet.name}"))

	def test_unrecognised_sort_falls_back_to_relevance(self):
		discussion = self.create_discussion(
			"Fallback sort thread",
			"fallbackneedle stays findable when the sort is not one we offer",
		)
		drain_search_index_queue()

		results = self.search_as(self.member, "fallbackneedle", sort_by="owner; drop table")

		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{discussion.name}"])

	def test_date_sorts_follow_time_strictly_and_break_ties_by_relevance(self):
		strong = self.create_discussion("Daybreakneedle planning", "daybreakneedle is the whole topic here")
		weak = self.create_discussion(
			"Weekly sync notes",
			"a long update that mentions daybreakneedle once among many other unrelated words",
		)
		strong_id, weak_id = f"GP Discussion:{strong.name}", f"GP Discussion:{weak.name}"

		def search_at(strong_time, weak_time, sort_by):
			for doc, value in ((strong, strong_time), (weak, weak_time)):
				frappe.db.set_value("GP Discussion", doc.name, "last_post_at", value, update_modified=False)
				update_doc_index(frappe.get_doc("GP Discussion", doc.name))
			drain_search_index_queue()
			return self.discussion_ids(self.search_as(self.member, "daybreakneedle", sort_by=sort_by))

		# Same day, the weaker match is newer: time wins over relevance.
		self.assertEqual(
			search_at("2024-05-01 10:00:00", "2024-05-01 11:00:00", "last_post_at desc"), [weak_id, strong_id]
		)
		self.assertEqual(
			search_at("2024-05-01 10:00:00", "2024-05-01 11:00:00", "last_post_at asc"), [strong_id, weak_id]
		)
		# Same timestamp: the stronger match comes first in both directions.
		for sort_by in ("last_post_at desc", "last_post_at asc"):
			ids = search_at("2024-05-01 10:00:00", "2024-05-01 10:00:00", sort_by)
			self.assertEqual(ids, [strong_id, weak_id])

	def test_every_search_mode_escapes_indexed_markup(self):
		payload = "&lt;img src=x onerror=alert(1)&gt;"
		discussion = self.create_discussion(f"xssneedle {payload}", f"<p>xssneedle {payload}</p>")
		drain_search_index_queue()
		doc_id = f"GP Discussion:{discussion.name}"

		browsed = self.search_as(self.member, "", filters={"project": [self.space.name]})
		relevance_match = self.search_as(self.member, "xssneedle")
		sorted_match = self.search_as(self.member, "xssneedle", sort_by="last_post_at desc")

		for results in (browsed, relevance_match, sorted_match):
			result = next(result for result in results if result["id"] == doc_id)
			for field in ("title", "content"):
				self.assertNotIn("<img", result[field])
				self.assertIn(payload, result[field])
				if results is not browsed:
					self.assertIn("<mark>xssneedle</mark>", result[field])

	def test_filters_alone_return_a_short_preview_of_long_content(self):
		discussion = self.create_discussion("Long browsable thread", "<p>" + "lengthy words " * 500 + "</p>")
		drain_search_index_queue()

		results = self.search_as(self.member, "", filters={"project": [self.space.name]})

		result = next(result for result in results if result["id"] == f"GP Discussion:{discussion.name}")
		self.assertTrue(result["content"].startswith("lengthy words"))
		self.assertLessEqual(len(result["content"]), 300)

	def test_missing_index_raises_the_gameplan_error_the_ui_handles(self):
		self.search.drop_index()

		with self.assertRaises(GameplanSearchIndexMissingError):
			self.search_as(self.member, "anything")

	def test_comment_results_carry_the_title_of_their_post(self):
		discussion = self.create_discussion("Quarterly roadmap", "A parent discussion")
		task = create_task("Fix the login page", self.space)
		create_comment(discussion, content="reftitleneedle on a discussion", owner=self.member)
		frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=task.name,
			content="reftitleneedle on a task",
		).insert(ignore_permissions=True)
		drain_search_index_queue()

		results = self.search_as(self.member, "reftitleneedle")

		self.assertEqual(
			{(result["reference_doctype"], result.get("reference_title")) for result in results},
			{("GP Discussion", "Quarterly roadmap"), ("GP Task", "Fix the login page")},
		)

	def test_search_filters_are_limited_to_the_fields_the_search_page_uses(self):
		discussion = self.create_discussion(
			"Filter field coverage",
			"filterfieldneedle is found through the supported filters",
		)
		drain_search_index_queue()

		results = self.search_as(
			self.member,
			"filterfieldneedle",
			filters={"project": [str(self.space.name)], "owner": ["Administrator"]},
		)
		self.assertEqual([result["id"] for result in results], [f"GP Discussion:{discussion.name}"])

		with self.assertRaises(frappe.ValidationError):
			self.search_as(self.member, "filterfieldneedle", filters={"reference_name": [discussion.name]})

	def test_moving_a_discussion_moves_its_comments_to_the_new_space_in_the_index(self):
		other_space = create_space(
			"Search Move Target Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		discussion = self.create_discussion("Moving thread", "A thread that changes space")
		comment = create_comment(
			discussion, content="movedcommentneedle follows its thread", owner=self.member
		)
		drain_search_index_queue()

		discussion.reload()
		move_discussion(discussion, other_space.name)
		drain_search_index_queue()

		def comment_ids_in(space):
			results = self.search_as(
				self.member, "movedcommentneedle", filters={"project": [str(space.name)]}
			)
			return [result["id"] for result in results]

		self.assertEqual(comment_ids_in(other_space), [f"GP Comment:{comment.name}"])
		self.assertEqual(comment_ids_in(self.space), [])

	def test_moving_a_task_moves_its_comments_to_the_new_space_in_the_index(self):
		other_space = create_space(
			"Search Task Move Target Space",
			self.community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member, self.second_member],
		)
		task = create_task("Moving task", self.space)
		comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Task",
			reference_name=task.name,
			content="movedtaskcommentneedle follows its task",
		).insert(ignore_permissions=True)
		drain_search_index_queue()

		task.reload()
		task.project = other_space.name
		task.save(ignore_permissions=True)
		drain_search_index_queue()

		def comment_ids_in(space):
			results = self.search_as(
				self.member, "movedtaskcommentneedle", filters={"project": [str(space.name)]}
			)
			return [result["id"] for result in results]

		self.assertEqual(comment_ids_in(other_space), [f"GP Comment:{comment.name}"])
		self.assertEqual(comment_ids_in(self.space), [])

	def test_a_very_long_list_of_visible_spaces_does_not_break_search(self):
		discussion = self.create_discussion("Zebrafish migration notes", "Long list of Spaces", self.space)
		drain_search_index_queue()
		# Everyone can see every General Space, and each is asked for twice, so a large site passed
		# more SQL parameters than SQLite allows (32,766) and every search returned nothing.
		visible = list(range(100_000, 140_000)) + [self.space.name, str(self.space.name)]
		with (
			self.as_user(self.member),
			patch.object(GameplanSearch, "get_search_filters", lambda self: {"project": visible}),
		):
			results = self.search.search("Zebrafish")["results"]
		self.assertEqual([str(row["name"]) for row in results], [str(discussion.name)])

	def test_filter_counts_cover_only_the_newest_rows_up_to_the_sample_size(self):
		self.create_discussion("Older Zebrafish note", "Body", self.space)
		self.create_discussion("Newer Zebrafish note", "Body", self.space)
		drain_search_index_queue()
		with self.as_user(self.member):
			full = self.search.get_filter_options()
			with patch("gameplan.search_sqlite.FACET_SAMPLE_ROWS", 1):
				sampled = self.search.get_filter_options()
		self.assertGreater(sum(full["doctypes"].values()), 1)
		self.assertEqual(sum(sampled["doctypes"].values()), 1)

	def test_filter_counts_are_kept_for_a_few_minutes_per_member(self):
		self.create_discussion("Zebrafish counts", "Body", self.space)
		drain_search_index_queue()
		key = f"gameplan:search_facets:{self.member}"
		self.addCleanup(frappe.cache.delete_value, key)
		with (
			self.as_user(self.member),
			patch.object(GameplanSearch, "_facet_cache_enabled", lambda self: True),
			patch.object(GameplanSearch, "_removed_discussions", return_value=[]) as removed,
		):
			first = self.search.get_filter_options()
			second = self.search.get_filter_options()
		self.assertEqual(first, second)
		self.assertEqual(removed.call_count, 1)


class TestDropSearchIndexForSortColumnsPatch(IsolatedSearchIndex, GameplanTestCase):
	INDEX_NAME = "test_gameplan_search_sort_patch.db"

	def setUp(self):
		super().setUp()
		self.isolate_search_index()

	def test_patch_removes_an_unfinished_build(self):
		temp_db_path = GameplanSearch()._get_db_path(is_temp=True)
		connection = sqlite3.connect(temp_db_path)
		connection.execute("CREATE VIRTUAL TABLE search_fts USING fts5(title, content)")
		connection.close()

		drop_search_index_for_sort_columns.execute()

		self.assertFalse(os.path.exists(temp_db_path))
