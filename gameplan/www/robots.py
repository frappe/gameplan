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
	return {"robots_txt": "\n\n".join(filter(None, (configured.strip(), gameplan_robots_rules())))}


def gameplan_robots_rules() -> str:
	"""Allow crawling of anonymous-readable spaces and disallow the rest of /g/."""
	lines = ["# Gameplan: only spaces anyone may read without signing in.", "User-agent: *"]
	if public_access_enabled():
		lines += ["Allow: /g$", "Allow: /g?", "Allow: /g/?", "Allow: /g/$"]
		spaces = frappe.get_all(
			"GP Project",
			filters={"is_anonymous_readable": 1},
			fields=["team", "name"],
			order_by="team asc, name asc",
			as_list=True,
		)
		for team in dict.fromkeys(team for team, _ in spaces):
			path = community_path(team)
			lines += [f"Allow: {path}$", f"Allow: {path}?"]
		lines.append(f"Sitemap: {get_url('/gameplan_sitemap.xml')}")
		lines += [f"Allow: /g/community/{quote(str(t))}/space/{quote(str(n))}/" for t, n in spaces]
	lines.append("Disallow: /g/")
	return "\n".join(lines)
