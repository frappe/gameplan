# Copyright (c) 2026, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class GPDeletedDraft(Document):
	"""The name of a deleted GP Draft, kept so that a stale tab or device cannot create a
	draft under that name again. It holds no content."""
