# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import frappe
from frappe.query_builder.functions import Count, Max, Min

from gameplan.gameplan.doctype.gp_project_visit.gp_project_visit import after_doctype_insert


def execute():
	merge_duplicates()
	after_doctype_insert()


def merge_duplicates():
	ProjectVisit = frappe.qb.DocType("GP Project Visit")
	groups = (
		frappe.qb.from_(ProjectVisit)
		.select(
			ProjectVisit.project,
			ProjectVisit.user,
			Min(ProjectVisit.name).as_("keep"),
			Max(ProjectVisit.last_visit).as_("last_visit"),
			Max(ProjectVisit.mark_all_read_at).as_("mark_all_read_at"),
		)
		.where(ProjectVisit.project.isnotnull() & ProjectVisit.user.isnotnull())
		.groupby(ProjectVisit.project, ProjectVisit.user)
		.having(Count(ProjectVisit.name) > 1)
	).run(as_dict=True)

	for group in groups:
		(
			frappe.qb.update(ProjectVisit)
			.set(ProjectVisit.last_visit, group.last_visit)
			.set(ProjectVisit.mark_all_read_at, group.mark_all_read_at)
			.where(ProjectVisit.name == group.keep)
		).run()
		(
			frappe.qb.from_(ProjectVisit)
			.delete()
			.where(ProjectVisit.project == group.project)
			.where(ProjectVisit.user == group.user)
			.where(ProjectVisit.name != group.keep)
		).run()
