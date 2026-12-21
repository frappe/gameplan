# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Live public URLs, split into bounded sitemaps; never cache permission decisions."""

import math
from urllib.parse import urlencode

import frappe
from frappe.query_builder.functions import Count, Max
from frappe.utils import get_datetime, get_url

from gameplan.public_access import public_access_enabled
from gameplan.public_seo import community_path, discussion_path, page_number, public_viewer, space_path

no_cache, sitemap, SITEMAP_SIZE, SITEMAP_PATH = 1, 0, 1000, "/gameplan_sitemap.xml"
SECTIONS = {
	"communities": ("GP Team", ["name", "modified"], lambda r: community_path(r.name)),
	"spaces": ("GP Project", ["name", "modified", "team"], space_path),
	"discussions": (
		"GP Discussion",
		["name", "modified", "project", "team", "slug", "last_post_at"],
		discussion_path,
	),
}


def get_context(context):
	frappe.local.no_cache = True
	frappe.local.response_headers.update({"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"})
	context.links, context.sitemaps = [], []
	if not public_access_enabled():
		return context
	with public_viewer():
		section = frappe.form_dict.get("section")
		if not section:
			for name, (dt, _, _) in SECTIONS.items():
				t = frappe.qb.DocType(dt)
				n = (
					frappe.qb.get_query(dt, fields=[Count(t.name).as_("n")], ignore_permissions=False)
					.run(as_dict=True)[0]
					.n
				)
				context.sitemaps += [
					get_url(f"{SITEMAP_PATH}?{urlencode({'section': name, 'page': p})}")
					for p in range(1, math.ceil(n / SITEMAP_SIZE) + 1)
				]
			return context
		if section not in SECTIONS:
			frappe.throw("Page not found", frappe.DoesNotExistError)
		page = page_number(frappe.form_dict.get("page"))
		dt, fields, path_for = SECTIONS[section]
		rows = frappe.get_list(
			dt, fields=fields, order_by="name asc", start=(page - 1) * SITEMAP_SIZE, page_length=SITEMAP_SIZE
		)
		if not rows:
			if page > 1:
				frappe.throw("Page not found", frappe.DoesNotExistError)
			return context
		modified = {}
		if section == "discussions":
			projs = frappe.get_all(
				"GP Project",
				filters={"name": ["in", [r.project for r in rows]]},
				fields=["name", "team"],
				as_list=True,
			)
			teams = {str(n): team for n, team in projs}
			for r in rows:
				r.team = teams[str(r.project)]
			modified = discussion_updates(rows)
		context.links = [
			frappe._dict(
				loc=get_url(path_for(r)),
				lastmod=max(get_datetime(r.modified), modified.get(str(r.name), get_datetime(r.modified)))
				.date()
				.isoformat(),
			)
			for r in rows
		]
	return context


def discussion_updates(rows):
	updates = {
		str(r.name): max(get_datetime(r.modified), get_datetime(r.last_post_at or r.modified)) for r in rows
	}
	for dt, parent in (("GP Comment", "reference_name"), ("GP Poll", "discussion")):
		t = frappe.qb.DocType(dt)
		q = (
			frappe.qb.from_(t)
			.select(t[parent], Max(t.modified).as_("changed"))
			.where(t[parent].isin(list(updates)))
			.groupby(t[parent])
		)
		if dt == "GP Comment":
			q = q.where(t.reference_doctype == "GP Discussion")
		for r in q.run(as_dict=True):
			updates[str(r[parent])] = max(updates[str(r[parent])], get_datetime(r.changed))
	return updates
