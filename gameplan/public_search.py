# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Public forum search over the existing FTS index, with live permission checks."""

import frappe
from frappe.query_builder.functions import Count
from frappe.search.sqlite_search import MAX_SEARCH_RESULTS

import gameplan
from gameplan.permissions import guest_granted_project_query
from gameplan.public_access import public_access_enabled
from gameplan.public_payload import for_guest, handles_for, looks_like_user_id, users_for_handles
from gameplan.search_sqlite import GameplanSearch, content_fingerprint
from gameplan.visibility import anonymous_readable_criterion

PUBLIC_SEARCH_DOCTYPES = ("GP Discussion", "GP Comment")
PUBLIC_SEARCH_FILTERS = frozenset({"project", "team", "doctype"})
SEARCH_FILTERS = PUBLIC_SEARCH_FILTERS | {"owner", "tags"}
MAX_QUERY_LENGTH, MAX_QUERY_WORDS, MAX_FILTER_VALUES, MAX_PUBLIC_RESULTS = 200, 12, 20, 50


class PublicGameplanSearch(GameplanSearch):
	"""Reuse ranking and snippets, but verify every result against live permissions."""

	SEARCH_DOCTYPES = PUBLIC_SEARCH_DOCTYPES
	COMMENT_PARENTS = ("GP Discussion",)
	RESULT_LIMIT = MAX_PUBLIC_RESULTS

	def require_access(self):
		if not public_access_enabled():
			frappe.throw("Not permitted", frappe.PermissionError)

	def validate_filters(self, filters):
		return validate_search_filters(filters, anonymous=True)

	def space_criterion(self, Project, parent_doctype="GP Discussion"):
		return (Project.is_anonymous_readable == 1) & anonymous_readable_criterion(Project)

	def search(self, query: str, title_only=False, filters=None, sort_by=None):
		self.require_access()
		if not isinstance(query, str) or len(query) > MAX_QUERY_LENGTH:
			frappe.throw("Search is limited to 200 characters.")
		query = query.strip()
		if len(query.split()) > MAX_QUERY_WORDS:
			frappe.throw("Search is limited to 12 words.")
		filters = self.validate_filters(filters)
		if not self.index_exists():
			return self._empty_search_result(title_only, filters)
		if len(query) < 2:
			if not self._has_filters(filters) and not self._parse_sort_by(sort_by)[0]:
				return self._empty_search_result(title_only, filters)
			query = ""
		dts = [d for d in filters.get("doctype", self.SEARCH_DOCTYPES) if d in self.SEARCH_DOCTYPES]
		resp = super().search(query, title_only, {**filters, "doctype": dts}, sort_by=sort_by)
		results = self._public_results(resp["results"])[: self.RESULT_LIMIT]
		resp["results"] = results
		n = len(results)
		resp["summary"].update(
			applied_filters=filters, total_matches=n, returned_matches=n, filtered_matches=n
		)
		return resp

	def _expand_query_with_corrections(self, query):
		# Shared vocabulary includes private posts; never use it for suggestions.
		return query, None

	def get_filter_options(self):
		self.require_access()
		options = {k: {} for k in ("authors", "projects", "teams", "doctypes", "tags")}
		if not self.is_search_enabled() or not self.index_exists():
			return options
		P = frappe.qb.DocType("GP Project")
		spaces = frappe.qb.from_(P).select(P.name, P.team).where(self.space_criterion(P)).run(as_dict=True)
		options["projects"] = {str(s.name): 0 for s in spaces}
		options["teams"] = {s.team: 0 for s in spaces}
		options["doctypes"] = {dt: 0 for dt in self.SEARCH_DOCTYPES}
		return options

	def _public_results(self, results):
		live = self._live_rows(results)
		authors = handles_for({row.owner for row in live.values()})
		if gameplan.is_guest():
			authors[frappe.session.user] = frappe.session.user
		copy_keys = (
			"id",
			"doctype",
			"name",
			"title",
			"content",
			"modified",
			"reference_doctype",
			"reference_name",
		)
		out = []
		for r in results:
			row = live.get(r["id"])
			if not row or str(r["project"]) != str(row.project) or r["team"] != row.team:
				continue
			fp = content_fingerprint(
				self._process_content(row.get("title")), self._process_content(row.content)
			)
			if r.get("content_hash") != fp:
				continue
			if r["doctype"] == "GP Comment" and (
				r["reference_doctype"] != row.reference_doctype
				or str(r["reference_name"]) != str(row.reference_name)
			):
				continue
			out.append(
				{
					**{k: r.get(k) for k in copy_keys},
					"project": str(row.project),
					"team": row.team,
					"comments_count": row.get("comments_count") or 0,
					"author": authors.get(row.owner, ""),
					"reference_title": row.get("reference_title"),
				}
			)
		return out

	def _live_rows(self, results):
		rows = {}
		for dt in self.SEARCH_DOCTYPES:
			if not (names := [r["name"] for r in results if r["doctype"] == dt]):
				continue
			for query, C, P, Parent in self.live_queries(dt):
				content = C.description if dt == "GP Task" else C.content
				fields = [C.name, C.owner, content.as_("content"), P.name.as_("project"), P.team]
				fields += (
					[C.reference_name, C.reference_doctype, Parent.title.as_("reference_title")]
					if dt == "GP Comment"
					else [C.title, *([C.comments_count] if dt == "GP Discussion" else [])]
				)
				for row in query.select(*fields).where(C.name.isin(names)).run(as_dict=True):
					rows[f"{dt}:{row.name}"] = row
		return rows

	def live_queries(self, doctype):
		C, P = frappe.qb.DocType(doctype), frappe.qb.DocType("GP Project")
		for parent_dt in self.COMMENT_PARENTS if doctype == "GP Comment" else (doctype,):
			Parent = frappe.qb.DocType(parent_dt)
			q = frappe.qb.from_(C)
			if doctype == "GP Comment":
				q = (
					q.join(Parent)
					.on(C.reference_name == Parent.name)
					.where((C.reference_doctype == parent_dt) & C.deleted_at.isnull())
				)
			yield (
				q.join(P).on(Parent.project == P.name).where(self.space_criterion(P, parent_dt)),
				C,
				P,
				Parent,
			)


class GuestGameplanSearch(PublicGameplanSearch):
	"""Guests keep granted content and filters, verified against live rows."""

	SEARCH_DOCTYPES = tuple(GameplanSearch.INDEXABLE_DOCTYPES)
	COMMENT_PARENTS = ("GP Discussion", "GP Task")
	RESULT_LIMIT = MAX_SEARCH_RESULTS

	def require_access(self):
		if not gameplan.is_guest():
			frappe.throw("Not permitted", frappe.PermissionError)

	def space_criterion(self, Project, parent_doctype="GP Discussion"):
		granted = Project.name.isin(guest_granted_project_query(frappe.session.user))
		if parent_doctype != "GP Discussion" or not public_access_enabled():
			return granted
		return granted | super().space_criterion(Project)

	def validate_filters(self, filters):
		filters = validate_search_filters(filters, bounded=True)
		if owners := filters.get("owner", []):
			if any(looks_like_user_id(o) and o != frappe.session.user for o in owners):
				frappe.throw("Use profile handles to filter authors.", frappe.PermissionError)
			users = users_for_handles(owners)
			filters["owner"] = [users.get(o, o) for o in owners]
		return filters

	def search(self, *args, **kwargs):
		return for_guest(super().search(*args, **kwargs))

	def get_filter_options(self):
		options = super().get_filter_options()
		if not self.is_search_enabled() or not self.index_exists():
			return options
		Tag = frappe.qb.DocType("GP Tag Link")
		for dt in self.SEARCH_DOCTYPES:
			for q, C, P, _ in self.live_queries(dt):
				sel = q.select(C.owner, P.name.as_("project"), P.team, Count(C.name).as_("n"))
				for r in sel.groupby(C.owner, P.name, P.team).run(as_dict=True):
					for f, v in (
						("authors", r.owner),
						("projects", str(r.project)),
						("teams", r.team),
						("doctypes", dt),
					):
						options[f][v] = options[f].get(v, 0) + r.n
				if dt in PUBLIC_SEARCH_DOCTYPES:
					on = (Tag.parenttype == dt) & (Tag.parent == C.name) & (Tag.parentfield == "tags")
					for t in (
						q.join(Tag)
						.on(on)
						.select(Tag.label, Count(Tag.name).as_("n"))
						.groupby(Tag.label)
						.run(as_dict=True)
					):
						if t.label:
							options["tags"][t.label] = options["tags"].get(t.label, 0) + t.n
		return for_guest(options)


def search_for_viewer():
	if gameplan.is_anonymous():
		return PublicGameplanSearch()
	return GuestGameplanSearch() if gameplan.is_guest() else GameplanSearch()


def validate_search_filters(filters, *, anonymous=False, bounded=False):
	if filters is None or filters == "":
		return {}
	bounded = anonymous or bounded
	if isinstance(filters, str):
		if bounded and len(filters) > 8000:
			frappe.throw("Search filters are too long.")
		try:
			filters = frappe.parse_json(filters)
		except ValueError:
			frappe.throw("Search filters must be a JSON object.")
	if not isinstance(filters, dict):
		frappe.throw("Search filters must be an object.")
	if set(filters) - (PUBLIC_SEARCH_FILTERS if anonymous else SEARCH_FILTERS):
		frappe.throw(
			"Search contains an unsupported filter.",
			frappe.PermissionError if bounded else frappe.ValidationError,
		)
	validated = {}
	for field, values in filters.items():
		values = values if isinstance(values, list) else [values]
		if field == "project":
			values = [str(v) if type(v) is int else v for v in values]
		if any(not isinstance(v, str) or not v for v in values):
			frappe.throw("Search filter values must be non-empty text.")
		if bounded and (len(values) > MAX_FILTER_VALUES or any(len(v) > 140 for v in values)):
			frappe.throw("Each search filter must contain at most 20 short text values.")
		if field == "doctype" and any(v not in GameplanSearch.INDEXABLE_DOCTYPES for v in values):
			frappe.throw("Search contains an unsupported document type.")
		validated[field] = values.copy()
	return validated
