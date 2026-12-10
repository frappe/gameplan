# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors

from ..gp_reaction import on_doctype_update


def execute():
	"""Add the GP Reaction (user, creation) index on existing sites."""
	on_doctype_update()
