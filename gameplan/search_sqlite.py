# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt
import hashlib
import re
import sqlite3
import time
from collections import Counter

import frappe
from frappe import _
from frappe.search.sqlite_search import (
	MAX_RERANK_CANDIDATES,
	MAX_SEARCH_RESULTS,
	MIN_RECENCY_BOOST,
	RECENCY_DECAY_RATE,
	RECENT_HOURS_BOOST,
	RECENT_MONTH_BOOST,
	RECENT_QUARTER_BOOST,
	RECENT_WEEK_BOOST,
	SNIPPET_LENGTH,
	SQLiteSearch,
	SQLiteSearchIndexMissingError,
)
from frappe.utils import cint, cstr, escape_html, get_datetime

import gameplan
from gameplan.gameplan.doctype.gp_discussion.api import SORT_DIRECTIONS
from gameplan.permissions import project_access_criterion

INDEX_BUILD_FLAG = "discussions_index_in_progress"

SORT_COLUMNS = {
	"last_post_at": "modified",
	"creation": "creation",
	"comments_count": "comments_count",
}
DEFAULT_SORT_BY = "last_post_at desc"
CONTENT_PREVIEW_LENGTH = 300
# Fields the search page can filter on. Any other key is refused.
SEARCH_FILTER_FIELDS = frozenset({"owner", "project", "team", "doctype", "tags"})
LONG_FILTER_LIST = 500
# Filter counts cover the newest rows a member can see, and are kept for a few minutes.
FACET_SAMPLE_ROWS = 200_000
# A filter list longer than this is not usable, and the browser has to download all of it.
FACET_MAX_OPTIONS = 1000
MARK_START = "\x02"
MARK_END = "\x03"
FILTER_OPTIONS_CACHE_KEY = "gameplan:search_filter_options"
FILTER_OPTIONS_CACHE_TTL = 300
AUTHOR_OPTION_LIMIT = 100


class GameplanSearch(SQLiteSearch):
	"""
	Gameplan-specific search implementation extending FrappeSQLiteSearch.

	Provides full-text search for Gameplan documents with:
	- Permission filtering based on project access
	- Gameplan-specific document types (GP Discussion, GP Task, GP Page, GP Comment)
	- Custom scoring for different document types
	- Filter options for search interface
	"""

	INDEX_NAME = "gameplan_search.db"

	INDEX_SCHEMA = {
		"metadata_fields": [
			"team",
			"project",
			"tags",
			"owner",
			"reference_doctype",
			"reference_name",
			"content_hash",
			"creation",
			"comments_count",
		],
		"tokenizer": "unicode61 remove_diacritics 2 tokenchars '-_'",
	}

	INDEXABLE_DOCTYPES = {
		"GP Discussion": {
			"fields": [
				"name",
				"title",
				"content",
				{"modified": "last_post_at"},
				"creation",
				"comments_count",
				"project",
				"team",
				"owner",
			],
		},
		"GP Task": {
			"fields": [
				"name",
				"title",
				{"content": "description"},
				"modified",
				"creation",
				"comments_count",
				"project",
				"team",
				"owner",
			],
		},
		"GP Page": {
			"fields": ["name", "title", "content", "modified", "creation", "project", "team", "owner"],
		},
		"GP Comment": {
			"fields": [
				"name",
				"content",
				"modified",
				"creation",
				"reference_doctype",
				"reference_name",
				"owner",
				"hidden_at",
			],
			"filters": {"deleted_at": ("is", "not set"), "hidden_at": ("is", "not set")},
		},
	}

	def is_search_enabled(self):
		"""Check if search functionality is disabled via site config."""
		disabled = frappe.conf.get("disable_gameplan_search", False)
		return not disabled

	def index_exists(self):
		# Frappe's after-migrate job rebuilds indexes that lack the content fingerprint.
		if not super().index_exists():
			return False
		return any(
			row["name"] == "content_hash" for row in self.sql("PRAGMA table_info(search_fts)", read_only=True)
		)

	def raise_if_not_indexed(self):
		if not self.index_exists():
			raise GameplanSearchIndexMissingError

	def prepare_document(self, doc):
		"""Prepare a document for indexing with Gameplan-specific handling."""
		from gameplan.mixins.moderation import discussion_is_removed, is_removed, parent_discussion

		if is_removed(doc) or discussion_is_removed(parent_discussion(doc)):
			return None
		# Get base document from parent class
		document = super().prepare_document(doc)
		if not document:
			return None
		document["content_hash"] = content_fingerprint(document.get("title"), document.get("content"))

		if doc.doctype == "GP Comment":
			# For comments, we need to resolve the project from the reference
			project, team = self._get_project_team_for_comment(doc)
			document["project"] = project
			document["team"] = team

		if doc.doctype in ["GP Discussion", "GP Comment"]:
			# Use cached tags lookup instead of individual queries
			tags = self._get_tags_for_document(doc.doctype, doc.name)
			document["tags"] = " ".join(tags) if tags else None

		document["creation"] = get_datetime(doc.creation).timestamp()
		document["comments_count"] = cint(getattr(doc, "comments_count", 0))

		return document

	def _get_tags_for_document(self, doctype, docname):
		"""Get tags for a specific document using cached tag data or fallback query."""
		# If we have a tags cache (bulk indexing), use it
		if hasattr(self, "_tags_cache"):
			cache_key = f"{doctype}:{docname}"
			return self._tags_cache.get(cache_key, [])

		# Fallback: single document query (for individual reindexing)
		tags = frappe.qb.get_query(
			"GP Tag Link",
			fields=["label"],
			filters={"parenttype": doctype, "parent": docname, "parentfield": "tags"},
		).run(pluck=True)
		return tags or []

	def _load_all_tags(self):
		"""Load all tags for GP Discussion and GP Comment documents into memory."""
		self._tags_cache = {}

		# Fetch all tag links for discussions and comments in one query
		tag_links = frappe.qb.get_query(
			"GP Tag Link",
			fields=["parenttype", "parent", "label"],
			filters={"parenttype": ("in", ["GP Discussion", "GP Comment"]), "parentfield": "tags"},
		).run(as_dict=True)

		# Group tags by document
		for tag_link in tag_links:
			cache_key = f"{tag_link['parenttype']}:{tag_link['parent']}"
			if cache_key not in self._tags_cache:
				self._tags_cache[cache_key] = []
			self._tags_cache[cache_key].append(tag_link["label"])

	def build_index(self, **kwargs):
		"""Build search index with optimized tag loading."""
		# Pre-load all tags for bulk indexing performance
		self._load_all_tags()

		try:
			# Call parent build_index method
			super().build_index(**kwargs)
		finally:
			# Clear tags cache after indexing to free memory
			if hasattr(self, "_tags_cache"):
				delattr(self, "_tags_cache")

	def get_search_filters(self):
		"""
		Return permission filters based on accessible projects.
		"""
		accessible_projects = self._get_accessible_projects()
		# Frappe's SQLiteSearch overwrites a user filter when a permission filter uses
		# the same field. An upstream intersection API still needs opening; until then,
		# fold the selected spaces into Gameplan's permission filter so it only narrows.
		requested_projects = getattr(self, "_requested_projects", None)
		if requested_projects is not None:
			requested_projects = {
				cstr(project)
				for project in (
					requested_projects
					if isinstance(requested_projects, list | tuple | set)
					else [requested_projects]
				)
			}
			accessible_projects = [
				project for project in accessible_projects if cstr(project) in requested_projects
			]

		if not accessible_projects:
			# No accessible projects - return impossible condition
			return {"project": []}

		# Filter by accessible projects - convert to both string and int to handle type mismatches
		project_filters = []
		for project in accessible_projects:
			project_filters.append(str(project))
			try:
				project_filters.append(int(project))
			except (ValueError, TypeError):
				pass

		return {"project": list(set(project_filters))}  # Remove duplicates

	def _removed_discussions(self, projects):
		Discussion = frappe.qb.DocType("GP Discussion")
		return [
			str(name)
			for name in frappe.qb.from_(Discussion)
			.select(Discussion.name)
			.where(
				Discussion.project.isin(projects)
				& (Discussion.hidden_at.isnotnull() | Discussion.spam_removed_at.isnotnull())
			)
			.run(pluck=True)
		]

	def _get_accessible_projects(self):
		"""Get list of projects accessible to current user."""
		Project = frappe.qb.DocType("GP Project")
		query = frappe.qb.from_(Project).select(Project.name).distinct()
		criterion = project_access_criterion(Project)
		if criterion is not None:
			query = query.where(criterion)
		projects = query.run(pluck=True)
		return [cstr(p) for p in projects]

	def _get_project_team_for_comment(self, doc):
		"""Resolve project for a comment document with caching."""
		# Comments are linked to other documents, need to find the project from the reference
		if doc.reference_doctype and doc.reference_name:
			if not hasattr(self, "_comment_project_cache"):
				self._comment_project_cache = {}

			cache_key = f"{doc.reference_doctype}:{doc.reference_name}"

			if cache_key in self._comment_project_cache:
				return self._comment_project_cache[cache_key]

			result = frappe.db.get_value(doc.reference_doctype, doc.reference_name, ["project", "team"])
			if result:
				project_team = (result[0], result[1])
				self._comment_project_cache[cache_key] = project_team
				return project_team
			else:
				self._comment_project_cache[cache_key] = (None, None)

		return None, None

	@SQLiteSearch.scoring_function
	def _get_gameplan_doctype_boost(self, row, query, query_words):
		"""
		Provide custom scoring boosts for Gameplan document types.
		"""
		doctype = row["doctype"]
		if doctype == "GP Discussion":
			return 1.2
		return 1.0

	def _get_base_score(self, row, query):
		bm25_score = row["bm25_score"]
		if bm25_score is None:
			return 0.5
		if bm25_score < 0:
			return abs(bm25_score)
		if bm25_score == 0:
			return 1.0
		return 1.0 / (1.0 + bm25_score)

	def _get_title_boost(self, row, query, query_words):
		title_words = self._get_words(row["original_title"])
		query_words = self._get_words(query)

		if self._has_title_phrase_match(title_words, query_words):
			return 3.0

		if not query_words:
			return 1.0

		matched_words = sum(1 for word in query_words if self._has_matching_title_word(title_words, word))
		if not matched_words:
			return 1.0

		return 1.0 + (0.5 * matched_words / len(query_words))

	def _get_recency_boost(self, row, query):
		modified = self._get_row_value(row, "modified")
		if modified in (None, ""):
			return 1.0

		try:
			doc_timestamp = float(modified)
		except (TypeError, ValueError):
			return 1.0

		hours_old = (time.time() - doc_timestamp) / 3600
		days_old = hours_old / 24

		if hours_old <= 24:
			return RECENT_HOURS_BOOST
		if days_old <= 7:
			return RECENT_WEEK_BOOST
		if days_old <= 30:
			return RECENT_MONTH_BOOST
		if days_old <= 90:
			return RECENT_QUARTER_BOOST

		days_beyond_90 = days_old - 90
		return max(MIN_RECENCY_BOOST, RECENT_QUARTER_BOOST - (days_beyond_90 * RECENCY_DECAY_RATE))

	def _get_row_value(self, row, field, default=None):
		if hasattr(row, "keys") and field not in row.keys():
			return default

		try:
			return row[field]
		except (KeyError, IndexError, TypeError):
			return default

	def _get_words(self, text):
		return re.findall(r"\w+", (text or "").lower())

	def _has_title_phrase_match(self, title_words, query_words):
		if not query_words or len(query_words) > len(title_words):
			return False

		for index in range(len(title_words) - len(query_words) + 1):
			phrase_words = title_words[index : index + len(query_words)]
			if all(
				self._is_matching_title_word(title_word, query_word)
				for title_word, query_word in zip(phrase_words, query_words, strict=True)
			):
				return True

		return False

	def _has_matching_title_word(self, title_words, query_word):
		return any(self._is_matching_title_word(title_word, query_word) for title_word in title_words)

	def _is_matching_title_word(self, title_word, query_word):
		if title_word == query_word:
			return True
		return len(query_word) > 2 and title_word == f"{query_word}s"

	def _expand_query_with_corrections(self, query):
		# The shared vocabulary retains removed text, including hidden replies.
		return query, None

	def search(self, query, title_only=False, filters=None, sort_by=None):
		"""
		Enhanced search method that handles tag filtering using LIKE operations.
		"""
		if filters and not isinstance(filters, dict):
			frappe.throw(_("Search filters must be an object"), frappe.ValidationError)
		filters = filters.copy() if filters else {}
		unknown = set(filters) - SEARCH_FILTER_FIELDS
		if unknown:
			frappe.throw(
				_("Cannot filter search by {0}").format(", ".join(sorted(map(str, unknown)))),
				frappe.ValidationError,
			)
		self._requested_projects = filters.get("project")
		self._sort = self._parse_sort_by(sort_by)
		try:
			# Convert tag filters to LIKE filters for the parent search
			if "tags" in filters:
				tag_filters = filters.pop("tags")
				if tag_filters and isinstance(tag_filters, list) and len(tag_filters) > 0:
					# Convert to LIKE filter format for space-separated tag matching
					filters["tags"] = ["LIKE", tag_filters]

			if query:
				response = super().search(query, title_only, filters)
			elif not self._has_filters(filters) and not self._sort[0]:
				# With no query, a filter or an explicit sort browses; neither returns nothing.
				return self._empty_search_result(title_only, filters)
			else:
				if not self._sort[0]:
					self._sort = self._parse_sort_by(DEFAULT_SORT_BY)
				response = self._search_without_query(title_only, filters)
			# The async index may still contain text removed by moderation.
			if not (gameplan.is_anonymous() or gameplan.is_guest()):
				from gameplan.moderation import filter_removed_search_results

				response["results"] = filter_removed_search_results(response["results"])
				# Counts come from raw index rows, which can include removed posts.
				matches = len(response["results"])
				response["summary"].update(
					total_matches=matches, returned_matches=matches, filtered_matches=matches
				)
			if not (gameplan.is_anonymous() or gameplan.is_guest()):
				from gameplan.watched_word_payload import clean

				response["results"] = clean(response["results"])
		finally:
			del self._requested_projects
			del self._sort
		self._add_reference_titles(response.get("results", []))
		return response

	def _add_reference_titles(self, results):
		"""Set `reference_title` on comment results: the title of the post the comment is on."""
		names_by_doctype = {}
		for row in results:
			if row.get("doctype") == "GP Comment" and row.get("reference_doctype"):
				names_by_doctype.setdefault(row["reference_doctype"], set()).add(row["reference_name"])

		titles = {}
		for doctype, names in names_by_doctype.items():
			# Results are already limited to spaces the user can see, so their parents are too.
			for name, title in frappe.get_all(
				doctype, filters={"name": ("in", list(names))}, fields=["name", "title"], as_list=True
			):
				titles[(doctype, cstr(name))] = title

		for row in results:
			key = (row.get("reference_doctype"), cstr(row.get("reference_name")))
			if key in titles:
				row["reference_title"] = titles[key]

	def _has_filters(self, filters):
		return any((filters or {}).values())

	def _parse_sort_by(self, sort_by):
		tokens = cstr(sort_by).split()
		if len(tokens) != 2:
			return None, None

		column = SORT_COLUMNS.get(tokens[0])
		direction = tokens[1].lower()
		if not column or direction not in SORT_DIRECTIONS:
			return None, None

		return column, direction

	def _search_without_query(self, title_only, filters):
		if not self.is_search_enabled():
			return self._empty_search_result(title_only, filters)

		self.raise_if_not_indexed()
		start_time = time.time()
		all_filters = {**filters, **self.get_search_filters()}

		try:
			raw_results = self._execute_search_query(None, title_only, all_filters)
		except sqlite3.Error as e:
			frappe.log_error(f"Search query failed: {e}")
			raw_results = []

		results = self._process_search_results(raw_results, "")
		return {
			"results": results,
			"summary": {
				"duration": round(time.time() - start_time, 3),
				"total_matches": len(raw_results),
				"returned_matches": len(raw_results),
				"corrected_words": None,
				"corrected_query": None,
				"title_only": title_only,
				"filtered_matches": len(results),
				"applied_filters": filters,
			},
		}

	def _execute_search_query(self, fts_query, title_only, filters):
		sort_column, sort_direction = getattr(self, "_sort", (None, None))
		select_clause, params = self._build_select(title_only, bool(fts_query))
		filter_conditions, filter_params = self._build_filter_conditions(filters)

		conditions = []
		if fts_query:
			conditions.append("search_fts MATCH ?")
			params.append(fts_query)
			if title_only:
				conditions.append("title MATCH ?")
				params.append(fts_query)
		conditions.extend(filter_conditions)
		params.extend(filter_params)

		if sort_column:
			# Strict order by the sort column; relevance only breaks ties.
			order_by = f"CAST({sort_column} AS REAL) {sort_direction.upper()}"
			if fts_query:
				order_by += ", bm25_score"
			params.append(MAX_SEARCH_RESULTS)
		else:
			order_by = "bm25_score"
			params.append(max(MAX_SEARCH_RESULTS, MAX_RERANK_CANDIDATES))

		where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
		sql = f"""
			SELECT {select_clause}
			FROM search_fts
			{where_clause}
			ORDER BY {order_by}
			LIMIT ?
		"""
		return self.sql(sql, tuple(params), read_only=True)

	def _process_search_results(self, raw_results, query):
		results = super()._process_search_results(raw_results, query)
		if getattr(self, "_sort", (None, None))[0]:
			# The parent reorders by relevance; keep the SQL order instead.
			results.sort(key=lambda result: result["original_rank"])
			for rank, result in enumerate(results, 1):
				result["modified_rank"] = rank
		for result in results:
			for field in ("title", "content"):
				if result.get(field):
					result[field] = self._escape_marked(result[field])
		return results

	def _escape_marked(self, text):
		return escape_html(cstr(text)).replace(MARK_START, "<mark>").replace(MARK_END, "</mark>")

	def _build_select(self, title_only, has_match):
		select_fields = ["doc_id"]
		params = []

		if has_match:
			title_index = self._get_text_field_column_index("title")
			select_fields.append(f"highlight(search_fts, {title_index}, ?, ?) as title")
			params.extend((MARK_START, MARK_END))
		else:
			select_fields.append("title")

		if has_match and not title_only:
			content_index = self._get_text_field_column_index("content")
			select_fields.append(f"snippet(search_fts, {content_index}, ?, ?, '...', ?) as content")
			params.extend((MARK_START, MARK_END, SNIPPET_LENGTH))
		else:
			select_fields.append("substr(content, 1, ?) as content")
			params.append(CONTENT_PREVIEW_LENGTH)

		select_fields.extend(field for field in self.schema["metadata_fields"] if field != "doc_id")
		select_fields.append("bm25(search_fts) as bm25_score" if has_match else "NULL as bm25_score")
		select_fields.append("title as original_title")

		return ", ".join(select_fields), params

	def _build_filter_conditions(self, filters):
		conditions = []
		params = []

		for field, values in filters.items():
			if not values:
				if isinstance(values, list):
					conditions.append("1=0")
			elif not isinstance(values, list):
				conditions.append(f"{field} = ?")
				params.append(values)
			elif len(values) == 2 and values[0] == "LIKE":
				conditions.append("(" + " OR ".join([f"{field} LIKE ?"] * len(values[1])) + ")")
				params.extend(f"%{value}%" for value in values[1])
			elif len(values) > LONG_FILTER_LIST:
				# SQLite refuses more than 32,766 bound values and a member of 20,000
				# Spaces sends 40,000 project ids, so a long list goes in as one JSON value.
				conditions.append(f"{field} IN (SELECT value FROM json_each(?))")
				params.append(frappe.as_json(values))
			else:
				placeholders = ",".join(["?"] * len(values))
				conditions.append(f"{field} IN ({placeholders})")
				params.extend(values)

		return conditions, params

	def get_filter_options(self):
		"""
		Return filter options for the search interface.

		Returns:
			dict: Available filter options with counts
				- authors: dict mapping the AUTHOR_OPTION_LIMIT most active user names to counts
				- projects: dict mapping project names to counts
				- teams: dict mapping team names to counts
				- doctypes: dict mapping doctype names to counts
				- tags: dict mapping tag names to counts
		"""
		options = self._cached_filter_options()
		if options is None:
			return {"authors": {}, "projects": {}, "teams": {}, "doctypes": {}, "tags": {}}
		top_authors = sorted(options["authors"].items(), key=lambda author: author[1], reverse=True)
		return {**options, "authors": dict(top_authors[:AUTHOR_OPTION_LIMIT])}

	def get_author_counts(self, authors):
		counts = (self._cached_filter_options() or {}).get("authors", {})
		return {author: counts[author] for author in authors if author in counts}

	def _cached_filter_options(self):
		if not self.is_search_enabled() or not self.index_exists():
			return None
		accessible_projects = self._get_accessible_projects()
		if not accessible_projects:
			return None
		spaces = hashlib.sha1(",".join(sorted(accessible_projects)).encode()).hexdigest()
		key = f"{FILTER_OPTIONS_CACHE_KEY}:{self.db_name}:{spaces}"
		if not self._facet_cache_enabled():
			return self._count_filter_options(accessible_projects)
		options = frappe.cache.get_value(key)
		if options is None:
			options = self._count_filter_options(accessible_projects)
			frappe.cache.set_value(key, options, expires_in_sec=FILTER_OPTIONS_CACHE_TTL)
		return options

	def _index_documents(self, documents):
		super()._index_documents(documents)
		clear_filter_options_cache()

	def remove_doc(self, doctype, docname):
		super().remove_doc(doctype, docname)
		clear_filter_options_cache()

	def _count_filter_options(self, accessible_projects):
		# Rows of removed discussions and their replies can outlive the removal in the index:
		# replies stay indexed so a restore can reuse them. Index rows store names as numbers
		# or text depending on the doctype, so compare them as text. Both lists go in as JSON,
		# because SQLite refuses more than 32,766 bound values.
		removed_list = "(SELECT value FROM json_each(?))"
		scope = (
			"CAST(project AS TEXT) IN (SELECT value FROM json_each(?)) AND NOT ("
			f"(doctype IS 'GP Discussion' AND CAST(name AS TEXT) IN {removed_list}) OR "
			f"(reference_doctype IS 'GP Discussion' AND CAST(reference_name AS TEXT) IN {removed_list}))"
		)
		removed = frappe.as_json(self._removed_discussions(accessible_projects))
		params = [frappe.as_json([str(project) for project in accessible_projects]), removed, removed]
		# One pass over the newest rows the member can see. Counting every row took minutes
		# on millions of posts and ran on each visit to the search page.
		sample = f"""
			SELECT owner, CAST(project AS TEXT) AS project, team, doctype, tags
			FROM search_fts
			WHERE {scope}
			ORDER BY rowid DESC
			LIMIT {FACET_SAMPLE_ROWS}
		"""
		conn = self._get_connection(read_only=True)
		try:
			rows = conn.execute(sample, params).fetchall()
		finally:
			conn.close()

		author_counts, project_counts, team_counts, doctype_counts, tag_counts = (Counter() for _ in range(5))
		for row in rows:
			author_counts[row["owner"]] += 1
			project_counts[row["project"]] += 1
			doctype_counts[row["doctype"]] += 1
			if row["team"] is not None:
				team_counts[row["team"]] += 1
			# Tags are one space-separated string per row.
			tag_counts.update((row["tags"] or "").split())

		def ranked(counts):
			return dict(counts.most_common(FACET_MAX_OPTIONS))

		options = {
			"authors": ranked(author_counts),
			"projects": ranked(project_counts),
			"teams": ranked(team_counts),
			"doctypes": ranked(doctype_counts),
			"tags": ranked(tag_counts),
		}
		return options

	def _facet_cache_enabled(self):
		# Tests change the index and read the counts straight away.
		return not frappe.in_test


def clear_filter_options_cache():
	frappe.cache.delete_keys(FILTER_OPTIONS_CACHE_KEY)


def content_fingerprint(title, content):
	"""Identify the exact normalized text stored with an indexed search result."""
	return hashlib.sha256(frappe.as_json([title or "", content or ""]).encode()).hexdigest()


class GameplanSearchIndexMissingError(SQLiteSearchIndexMissingError):
	pass


def enqueue_comment_reindex_on_move(doc):
	"""Queue `reindex_comments` for `doc` when this save moved it to another space.

	Call from `on_update`. A new document has no comments yet, so inserts are skipped."""
	if not doc.get_doc_before_save() or not doc.has_value_changed("project"):
		return

	frappe.enqueue(
		"gameplan.search_sqlite.reindex_comments",
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		enqueue_after_commit=True,
		now=frappe.in_test,
	)


def reindex_comments(reference_doctype, reference_name):
	"""Re-index every comment on a document. A comment's space and community come from
	its parent, so they go stale in the index when the parent moves to another space."""
	search = GameplanSearch()
	if not (search.is_search_enabled() and search.index_exists()):
		return

	comments = frappe.get_all(
		"GP Comment",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"deleted_at": ("is", "not set"),
		},
		pluck="name",
	)
	for name in comments:
		search.index_doc("GP Comment", name)


def rebuild_index():
	"""Rebuild the search index from scratch in the current process.

	Dropping the file first is what makes this a *re*build. ``SQLiteSearch.build_index``
	only issues ``DELETE FROM search_fts`` on the fresh-file path — the ``DELETE`` is
	guarded by ``temp_db_path``, which is set only when ``index_exists()`` is false — so
	calling it over an existing index upserts the current database on top of whatever
	the index already held. Every row for a document that has since been deleted
	survives, which is how an index ends up with orders of magnitude more rows than the
	site has documents.

	Callers are the flows that have just replaced the entire corpus (demo reseed, UI
	test scenario reset), so a stale row is never merely out of date — it points at a
	document that no longer exists.
	"""
	search = GameplanSearch()
	search.drop_index()
	search.build_index()
