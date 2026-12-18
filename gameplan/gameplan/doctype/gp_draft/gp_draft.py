# Copyright (c) 2025, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import re
from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from gameplan.poll_blocks import poll_draft_end
from gameplan.utils.document import with_stored_document
from gameplan.visibility import VISIBILITY_GENERAL

# Edit drafts finish on the post or comment they edit; new-comment drafts finish on the
# discussion or task they reply to.
COMMIT_TARGET_DOCTYPES = ("GP Discussion", "GP Task", "GP Comment")

# The name a client gives a draft when it starts one: 20 lowercase letters and digits.
CLIENT_NAME = re.compile(r"[a-z0-9]{20}")


class GPDraft(Document):
	def before_insert(self):
		# The v2 API skips naming hooks when the client supplies a name.
		name = self.name
		self._client_name = name
		if not name:
			return
		if not isinstance(name, str) or not CLIENT_NAME.fullmatch(name):
			frappe.throw(_("Invalid draft name"), frappe.ValidationError)
		if frappe.db.exists("GP Deleted Draft", name):
			frappe.throw(_("This draft was deleted"), frappe.DoesNotExistError)

	def autoname(self):
		if name := getattr(self, "_client_name", None):
			self.name = name

	def on_trash(self):
		retire_draft_name(self.name)

	def before_save(self):
		from gameplan.utils.sanitizer import sanitize_content

		self.content = sanitize_content(self.content)

	@staticmethod
	def get_list(query):
		GPDraft = frappe.qb.DocType("GP Draft")
		query = query.where(GPDraft.owner == frappe.session.user)
		return query

	def require_owner(self, action="modify"):
		if self.owner != frappe.session.user:
			frappe.throw(_("You are not allowed to {0} this draft").format(action))

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def schedule(self, scheduled_at: str | datetime):
		"""Publish this discussion draft later. The row stays a draft — still editable, still
		auto-saved — with a time on it; `publish_due_drafts` turns it into a discussion at
		that minute, as this user."""
		self.require_owner("schedule")
		if self.type != "Discussion":
			frappe.throw(_("Only discussion drafts can be scheduled"))
		if not self.title or not self.project:
			frappe.throw(_("Add a title and pick a Space before scheduling"))
		scheduled_at = get_datetime(scheduled_at)
		if scheduled_at <= now_datetime():
			frappe.throw(_("Pick a time in the future"))
		poll_ends_at = poll_draft_end(self.content)
		if poll_ends_at and poll_ends_at <= scheduled_at:
			frappe.throw(_("The poll ends before this post goes out. Change one of the times."))
		self.scheduled_at = scheduled_at
		self.save()
		return self.scheduled_at

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def unschedule(self):
		"""Cancel the scheduled publish time of this draft. Owner only."""
		self.require_owner("schedule")
		self.scheduled_at = None
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def publish(self):
		"""Publish this discussion draft and delete it. Owner only. Returns the new discussion name."""
		self.require_owner("publish")

		if self.type == "Discussion":
			content = remove_query_params_from_images(self.content)
			# New editor uploads are unattached and get picked up by HasAttachments on
			# insert. Older drafts can still have files attached to the draft itself;
			# move those before deleting the draft so Frappe doesn't cascade-delete them.
			discussion = frappe.new_doc(
				"GP Discussion", title=self.title, content=content, project=self.project
			).insert()
			self.move_attachments_to(discussion)

			self.delete()
			return discussion.name

	def commit(self, reference_doctype: str, reference_name: str):
		"""Finalize an edit/comment draft whose content has already been saved onto its
		target document. Reparents any draft-owned attachments onto the target (so they
		survive the draft deletion) and clears the ?fid= query params that otherwise hide
		the migrated images, then deletes the draft."""
		self.require_owner("commit")
		if reference_doctype not in COMMIT_TARGET_DOCTYPES:
			frappe.throw(_("Drafts cannot be committed to {0}").format(reference_doctype))

		target = frappe.get_doc(reference_doctype, reference_name)
		target.check_permission("write")
		self.move_attachments_to(target)

		# a task keeps its text in description, the other targets in content
		field = "description" if reference_doctype == "GP Task" else "content"
		text = target.get(field) or ""
		cleaned = remove_query_params_from_images(text)
		if cleaned != text:
			target.set(field, cleaned)
			target.save()

		self.delete()

	def finish(self, doc):
		"""Delete this draft now that `doc` holds its text: the post or comment it edited, or
		the comment it replied with. See `finish_draft`."""
		self.require_owner("finish")
		if not self.wrote(doc):
			frappe.throw(_("This draft is for something else"), frappe.ValidationError)
		self.move_attachments_to(doc)
		self.delete()

	def wrote(self, doc) -> bool:
		"""Whether `doc` is what this draft was written for: the document an edit draft edits,
		or a new comment on what a reply draft replies to."""
		if self.mode == "Edit":
			target = (doc.doctype, doc.name)
		elif self.type == "Comment" and doc.doctype == "GP Comment" and doc.flags.in_insert:
			target = (doc.reference_doctype, doc.reference_name)
		else:
			return False
		return bool(self.reference_doctype and self.reference_name) and (
			self.reference_doctype,
			str(self.reference_name),
		) == (target[0], str(target[1]))

	def move_attachments_to(self, doc):
		attachments = frappe.qb.get_query(
			"File",
			filters={"attached_to_doctype": self.doctype, "attached_to_name": self.name},
		).run(pluck="name")
		for attachment in attachments:
			frappe.db.set_value(
				"File",
				attachment,
				{"attached_to_doctype": doc.doctype, "attached_to_name": doc.name},
				update_modified=False,
			)


def finish_draft(doc):
	"""Delete the draft a write was composed in, in the same request as the write.

	The client names its draft with a `draft` key beside the fields it saves, as in
	`POST /api/v2/document/GP Comment {reference_doctype, reference_name, content, draft}`.
	Saving the text and deleting its draft in one transaction means a reload can never find
	a draft of text that was already posted. A name with no row yet is retired, so an
	auto-save still on its way cannot create the draft afterwards.

	GP Comment and GP Discussion call this at the end of `on_update`.
	"""
	name = doc.get("draft")
	if not name:
		return
	# Once per request: a later save of this same object is not the draft's write.
	doc.draft = None
	# It comes straight from the request body. Anything but a name would reach the
	# database as a filter.
	if not isinstance(name, str):
		frappe.throw(_("Invalid draft name"), frappe.ValidationError)

	if frappe.db.exists("GP Draft", {"name": name}):
		frappe.get_doc("GP Draft", name).finish(doc)
	elif CLIENT_NAME.fullmatch(name):
		retire_draft_name(name)

	# Images uploaded into the draft point at its copy of the file (?fid=). The file now
	# belongs to this document, so drop the pointer. Written straight to the database:
	# another save would run every hook again and mark a new comment as edited.
	content = doc.content or ""
	cleaned = remove_query_params_from_images(content)
	if cleaned != content:
		doc.db_set("content", cleaned, update_modified=False)


def retire_draft_name(name: str):
	"""Remember a draft's name, so a stale tab or device cannot create the draft again."""
	frappe.get_doc({"doctype": "GP Deleted Draft", "name": name}).insert(
		ignore_permissions=True, ignore_if_duplicate=True
	)


def _keep_newest_singleton(filters: dict) -> str | None:
	"""Resolve a singleton draft to one row, self-healing duplicates.

	A singleton is keyed by (owner, type, mode, reference), but creation is a check-then-act
	(find then insert), so two tabs/devices racing — or the offline orphan-recovery sweep — can
	rarely leave more than one row for the same logical draft. Rather than lock every create, we
	collapse on read: keep the most recently modified row and delete the stale siblings. Returns
	the surviving name, or None."""
	names = frappe.get_all("GP Draft", filters=filters, order_by="modified desc", pluck="name")
	for stale in names[1:]:
		frappe.delete_doc("GP Draft", stale, ignore_permissions=False, delete_permanently=True)
	return names[0] if names else None


@frappe.whitelist(methods=["POST"])
def find_my_draft(
	type: str,
	mode: str = "New",
	reference_doctype: str | None = None,
	reference_name: str | None = None,
):
	"""Return the current user's singleton draft for a given target, or None.

	Singleton drafts (a comment-in-progress on a discussion, an in-flight edit of a
	post/comment) are keyed by (owner, type, mode, reference) so the same logical edit
	resolves to one row across tabs and devices. New-discussion drafts are standalone
	and looked up by name instead, so they are not served here."""
	filters = {"owner": frappe.session.user, "type": type, "mode": mode}
	if not reference_name:
		# Without a reference this isn't a singleton lookup; keep the simple single-row read.
		name = frappe.db.get_value("GP Draft", filters, "name")
		return frappe.get_doc("GP Draft", name).as_dict() if name else None

	filters["reference_doctype"] = reference_doctype
	filters["reference_name"] = reference_name
	name = _keep_newest_singleton(filters)
	if not name:
		return None
	return frappe.get_doc("GP Draft", name).as_dict()


@frappe.whitelist(methods=["GET"])
def get_my_drafts():
	"""Return the current user's new-content drafts, enriched for the Drafts list.

	Covers two kinds of drafts and resolves the metadata each needs to render a row and
	route to it: new-discussion drafts (standalone), and new-comment drafts on a discussion
	(the reply composer's auto-saved buffer).

	A comment draft stores only its content plus a reference to the discussion, so we
	resolve the parent's title and its space/community here rather than forcing the client
	into N+1 lookups. Comment drafts whose discussion was deleted — or whose space the user
	can no longer access — are dropped, since they can't be shown or routed."""
	user = frappe.session.user
	rows = frappe.qb.get_query(
		"GP Draft",
		filters={"owner": user, "mode": "New", "type": ["in", ["Discussion", "Comment"]]},
		fields=[
			"name",
			"title",
			"content",
			"type",
			"project",
			"reference_doctype",
			"reference_name",
			"creation",
			"modified",
			"scheduled_at",
		],
		order_by="modified desc",
		ignore_permissions=False,
	).run(as_dict=True)

	# A rare create race can leave multiple drafts for one reply. Show only the newest (rows are
	# ordered by modified desc); the stale siblings are deleted by find_my_draft the next time that
	# reply composer opens. This endpoint stays a pure read so the drafts list can be a useList,
	# which a GET rolls back anyway.
	seen = set()
	deduped = []
	for r in rows:
		if r.type == "Comment" and r.reference_name:
			key = (r.reference_doctype, r.reference_name)
			if key in seen:
				continue
			seen.add(key)
		deduped.append(r)
	rows = deduped

	# Resolve parent discussions for comment drafts (permission-checked, so inaccessible
	# ones simply fall out and their drafts get skipped below).
	discussion_ids = list(
		{
			r.reference_name
			for r in rows
			if r.type == "Comment" and r.reference_doctype == "GP Discussion" and r.reference_name
		}
	)
	discussions = {}
	if discussion_ids:
		results = frappe.qb.get_query(
			"GP Discussion",
			filters={"name": ["in", discussion_ids]},
			fields=["name", "title", "project"],
			ignore_permissions=False,
		).run(as_dict=True)
		discussions = {str(d.name): d for d in results}

	# Batch-resolve spaces (title, community, privacy) for both kinds.
	project_ids = {r.project for r in rows if r.type == "Discussion" and r.project}
	project_ids |= {d.project for d in discussions.values() if d.project}
	projects = {}
	if project_ids:
		results = frappe.qb.get_query(
			"GP Project",
			filters={"name": ["in", list(project_ids)]},
			fields=["name", "title", "team", "visibility"],
			ignore_permissions=False,
		).run(as_dict=True)
		projects = {str(p.name): p for p in results}

	drafts = []
	for r in rows:
		if r.type == "Discussion":
			# A draft pinned to a space the user can no longer reach drops out of the
			# permission-checked project query above. Skip it instead of leaking the raw
			# space id (and a route that would 404) the same way the comment branch does.
			if r.project and not projects.get(str(r.project)):
				continue
			project = projects.get(str(r.project)) if r.project else None
			drafts.append(
				{
					"name": r.name,
					"kind": "discussion",
					"owner": user,
					"title": r.title,
					"content": r.content,
					"modified": r.modified,
					"creation": r.creation,
					"space": r.project,
					"space_title": project.title if project else None,
					"community": project.team if project else None,
					"visibility": project.visibility if project else VISIBILITY_GENERAL,
					"discussion": None,
					"scheduled_at": r.scheduled_at,
				}
			)
		elif r.type == "Comment" and r.reference_doctype == "GP Discussion":
			discussion = discussions.get(str(r.reference_name))
			if not discussion:
				continue  # parent discussion gone or not accessible
			project = projects.get(str(discussion.project)) if discussion.project else None
			if not project:
				continue  # can't route without a resolvable space/community
			drafts.append(
				{
					"name": r.name,
					"kind": "comment",
					"owner": user,
					"title": discussion.title,
					"content": r.content,
					"modified": r.modified,
					"creation": r.creation,
					"space": discussion.project,
					"space_title": project.title,
					"community": project.team,
					"visibility": project.visibility,
					"discussion": r.reference_name,
				}
			)

	return drafts


@frappe.whitelist(methods=["POST"])
def publish_draft(name: str):
	"""Publish a discussion draft by name. Returns the new GP Discussion name."""
	return frappe.get_doc("GP Draft", name).publish()


@frappe.whitelist(methods=["POST"])
def schedule_draft(name: str, scheduled_at: str | datetime):
	"""Schedule a discussion draft for `scheduled_at` (site time). Returns the stored time."""
	return frappe.get_doc("GP Draft", name).schedule(scheduled_at)


@frappe.whitelist(methods=["POST"])
def unschedule_draft(name: str):
	"""Cancel the scheduled publish time of draft `name`. Owner only."""
	frappe.get_doc("GP Draft", name).unschedule()


def publish_due_drafts():
	"""Scheduler entry (every tick, so to the minute): publish every draft whose time has
	come, each as its own author, so the discussion is theirs and their permissions decide.
	A draft that cannot be published — space archived, access gone — keeps its content, loses
	its time and shows up in the author's Drafts again, with the reason in the Error Log."""
	due = frappe.get_all(
		"GP Draft",
		filters=[
			["type", "=", "Discussion"],
			["scheduled_at", "is", "set"],
			["scheduled_at", "<=", now_datetime()],
		],
		fields=["name", "owner"],
		order_by="scheduled_at asc",
	)
	for row in due:
		frappe.set_user(row.owner)
		frappe.db.savepoint("scheduled_draft")
		try:
			scheduled_at = frappe.db.get_value("GP Draft", row.name, "scheduled_at", for_update=True)
			if not scheduled_at or get_datetime(scheduled_at) > now_datetime():
				continue
			frappe.get_doc("GP Draft", row.name).publish()
		except Exception:
			frappe.db.rollback(save_point="scheduled_draft")
			frappe.log_error(title=f"Scheduled draft {row.name} could not be published")
			frappe.db.set_value("GP Draft", row.name, "scheduled_at", None, update_modified=False)
		finally:
			frappe.set_user("Administrator")


@frappe.whitelist(methods=["POST"])
def commit_draft(name: str, reference_doctype: str, reference_name: str):
	"""Finalize an edit/comment draft after its content has been saved onto the target.
	See GPDraft.commit for the attachment-migration rationale.

	The app now names the draft in the write itself (`finish_draft`). This stays for tabs
	still running an older build, and can go once those have reloaded."""
	draft = frappe.get_doc("GP Draft", name)
	draft.commit(reference_doctype, reference_name)


@frappe.whitelist(methods=["POST"])
def bulk_delete(names: list[str]):
	"""Frappe v16 shim for the per-DocType bulk-delete endpoint added in v17.

	Remove this duplicate once Gameplan's minimum supported Frappe version is v17.
	"""
	if not isinstance(names, list):
		frappe.throw("'names' must be a list", frappe.ValidationError)

	deleted = []
	failed = []
	for name in names:
		if not isinstance(name, str | int):
			failed.append({"name": name, "error": "'name' must be a string or integer"})
			continue

		name = str(name)
		frappe.db.savepoint("bulk_delete_drafts")
		try:
			draft = frappe.get_doc("GP Draft", name)
			draft.check_permission("delete")
			draft.delete()
			deleted.append(name)
		except Exception as exc:
			frappe.db.rollback(save_point="bulk_delete_drafts")
			failed.append({"name": name, "error": str(exc)})

	return {
		"deleted": deleted,
		"failed": failed,
		"total": len(names),
		"success_count": len(deleted),
		"failure_count": len(failed),
	}


def remove_query_params_from_images(content):
	# replace strings like src="/path/to/image.jpg?fid=param" with src="/path/to/image.jpg"
	# because when we publish draft, images linked to the draft are deleted
	# presence of fid=<name> in the image url prevents the image from being displayed
	pattern = r'(src="[^"]+)\?[^"]*(")'
	return re.sub(pattern, r"\1\2", content)
