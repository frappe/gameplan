# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt


import frappe

from gameplan.gameplan.doctype.gp_draft.gp_draft import (
	CLIENT_NAME,
	remove_query_params_from_images,
	retire_draft_name,
)


class FinishesDraft:
	"""Delete the draft a write was composed in, in the same request as the write.

	The client names its draft with a `draft` key beside the fields it saves, as in
	`POST /api/v2/document/GP Comment {reference_doctype, reference_name, content, draft}`.
	Saving the text and deleting its draft in one transaction means a reload can never find
	a draft of text that was already posted. A name with no row yet is retired, so an
	auto-save still on its way cannot create the draft afterwards.

	Doctypes opt in by calling `finish_draft()` at the end of `on_update`.
	"""

	def finish_draft(self):
		name = self.get("draft")
		if not name:
			return
		# Once per request: a later save of this same object is not the draft's write.
		self.draft = None

		if frappe.db.exists("GP Draft", name):
			frappe.get_doc("GP Draft", name).finish(self)
		elif isinstance(name, str) and CLIENT_NAME.fullmatch(name):
			retire_draft_name(name)

		# Images uploaded into the draft point at its copy of the file (?fid=). The file now
		# belongs to this document, so drop the pointer. Written straight to the database:
		# another save would run every hook again and mark a new comment as edited.
		cleaned = remove_query_params_from_images(self.content or "")
		if cleaned != self.content:
			self.db_set("content", cleaned, update_modified=False)
