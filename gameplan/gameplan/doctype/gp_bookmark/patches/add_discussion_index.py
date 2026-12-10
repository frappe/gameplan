# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors

from ..gp_bookmark import on_doctype_update


def execute():
	"""Add the GP Bookmark discussion index on existing sites."""
	on_doctype_update()
