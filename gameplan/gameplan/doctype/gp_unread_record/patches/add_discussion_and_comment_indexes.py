# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors

from ..gp_unread_record import add_indexes


def execute():
	"""Add the discussion and comment indexes on GP Unread Record"""
	add_indexes()
