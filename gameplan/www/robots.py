# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Serve configured robots.txt rules plus Gameplan's live public-space crawler rules."""

from urllib.parse import quote

import frappe
from frappe.utils import get_url

from gameplan.public_access import public_access_enabled
from gameplan.public_seo import community_path

base_template_path = "www/robots.txt"
no_cache = 1


def get_context(context):
	configured = (
		frappe.db.get_single_value("Website Settings", "robots_txt")
		or (frappe.local.conf.robots_txt and frappe.read_file(frappe.local.conf.robots_txt))
		or ""
	)
	return {"robots_txt": "\n\n".join(part for part in (configured.strip(), gameplan_robots_rules()) if part)}


def gameplan_robots_rules() -> str:
	"""Allow crawling of anonymous-readable spaces and disallow the rest of /g/."""
	lines = ["# Gameplan: only spaces anyone may read without signing in.", "User-agent: *"]
	if public_access_enabled():
		lines.extend(["Allow: /g$", "Allow: /g?", "Allow: /g/?", "Allow: /g/$"])
		Project = frappe.qb.DocType("GP Project")
		spaces = (
			frappe.qb.from_(Project)
			.select(Project.team, Project.name)
			.where(Project.is_anonymous_readable == 1)
			.orderby(Project.team)
			.orderby(Project.name)
			.run()
		)
		for team in dict.fromkeys(team for team, _ in spaces):
			path = community_path(team)
			lines.extend([f"Allow: {path}$", f"Allow: {path}?"])
		lines.append(f"Sitemap: {get_url('/gameplan_sitemap.xml')}")
		for team, name in spaces:
			lines.append(f"Allow: /g/community/{quote(str(team))}/space/{quote(str(name))}/")
	lines.append("Disallow: /g/")
	return "\n".join(lines)
