# Copyright (c) 2022, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

from typing import Literal

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr

from gameplan import badges
from gameplan.gameplan.doctype.gp_notification.gp_notification import GPNotification
from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import GPUnreadRecord
from gameplan.mixins.activity import HasActivity
from gameplan.mixins.archivable import check_if_space_is_archived
from gameplan.mixins.attachments import HasAttachments
from gameplan.mixins.backlinks import HasBacklinks
from gameplan.mixins.mentions import HasMentions
from gameplan.mixins.moderation import Moderatable
from gameplan.mixins.reactions import HasReactions, get_reactions_on
from gameplan.mixins.tags import HasTags
from gameplan.permissions import can_highlight_comment, content_has_permission, discussion_query_conditions
from gameplan.poll_blocks import insert_poll, sync_poll_block
from gameplan.public_payload import for_viewer
from gameplan.search_sqlite import enqueue_comment_reindex_on_move
from gameplan.utils import (
	get_document_revisions,
	html_to_text_preview,
	remove_empty_trailing_paragraphs,
	url_safe_slug,
)
from gameplan.utils.document import with_stored_document
from gameplan.visibility import is_anonymous_eligible_space, require_admin_to_publish

# A poll posted on its own in the thread, not one inside a reply or the opening post.
THREAD_POLLS = {"comment": ("is", "not set"), "opening_post": 0}


class GPDiscussion(
	Moderatable, HasActivity, HasAttachments, HasBacklinks, HasMentions, HasReactions, HasTags, Document
):
	# Class Configuration
	# GP Activity is removed in on_trash, not here. See remove_all_activities.
	on_delete_cascade = ["GP Comment", "GP Discussion Visit", "GP Poll"]
	on_delete_set_null = ["GP Notification"]
	activities = [
		"Discussion Closed",
		"Discussion Reopened",
		"Discussion Title Changed",
		"Discussion Pinned",
		"Discussion Unpinned",
		"Discussion Moved",
		"Discussion Referenced",
		"Comment Highlighted",
		"Comment Unhighlighted",
	]
	mentions_field = "content"
	tags_field = "content"
	attachments_field = "content"

	@staticmethod
	def get_list(query):
		from gameplan.watched_word_payload import list_query

		return list_query(query, "GP Discussion")

	get_list_query = get_list

	# Lifecycle Methods
	def as_dict(self, *args, **kwargs):
		d = super().as_dict(*args, **kwargs)
		last_visit = frappe.db.get_value(
			"GP Discussion Visit", {"discussion": str(self.name), "user": frappe.session.user}, "last_visit"
		)
		if last_visit:
			result = frappe.db.get_all(
				"GP Comment",
				filters={
					"reference_doctype": self.doctype,
					"reference_name": str(self.name),
					"creation": (">", last_visit),
				},
				order_by="creation asc",
				limit=1,
				pluck="name",
			)
			d.last_unread_comment = cstr(result[0]) if result else None
		else:
			d.last_unread_comment = "first_post"

		# Not THREAD_POLLS: unread polls also include comment polls.
		polls = frappe.db.get_all(
			"GP Poll",
			filters={"discussion": str(self.name), "opening_post": 0, "creation": (">", last_visit)},
			order_by="creation asc",
			limit=1,
			pluck="name",
		)
		d.last_unread_poll = polls[0] if polls else None
		d.is_bookmarked = self.is_bookmarked_by_current_user()
		d.views = frappe.db.count("GP Discussion Visit", {"discussion": str(self.name)})
		d.highlighted_reply = self.get_highlighted_reply()
		return for_viewer(self.doctype, d)

	def before_insert(self):
		check_if_space_is_archived(self, action="create", content_type="discussions")
		self.last_post_at = frappe.utils.now()
		self.update_participants_count()

	def after_insert(self):
		self.update_discussions_count()
		GPUnreadRecord.create_unread_records_for_discussion(self)

	def on_trash(self):
		self.remove_all_bookmarks()
		self.remove_all_activities()
		self.remove_all_reactions()
		frappe.db.delete("GP Backlink", {"discussion": str(self.name)})
		GPUnreadRecord.delete_unread_records_for_discussion(self.name)

	def after_delete(self):
		# Not in on_trash: that runs before the row is deleted, so the count would still include it.
		self.update_discussions_count()

	def validate(self):
		self.validate_moderation()
		before = self.get_doc_before_save()
		if before and self.has_value_changed("project"):
			require_admin_to_publish(
				is_anonymous_eligible_space(before.project), is_anonymous_eligible_space(self.project)
			)
		self.sanitize_content()
		self.title = self.title.strip()

	def on_update(self):
		self.notify_mentions()
		self.log_backlink_activities()
		self.log_title_update()
		self.attach_files_in_content()
		self.sync_unread_records_on_move()
		enqueue_comment_reindex_on_move(self)
		self.sync_poll()

	def sync_poll(self):
		"""Create, keep or remove the poll written into the opening post."""
		if not self.has_value_changed("content"):
			return
		sync_poll_block(
			self,
			self.opening_post_poll(),
			lambda draft: insert_poll(draft, discussion=self.name, opening_post=1),
			_("A discussion's opening post can only have one poll"),
		)

	def opening_post_poll(self):
		return frappe.db.get_value("GP Poll", {"discussion": str(self.name), "opening_post": 1})

	def sync_unread_records_on_move(self):
		# When a discussion moves to another space, realign its unread records so the count
		# follows it instead of staying attributed to (and stuck in) the old space.
		if self.has_value_changed("project"):
			GPUnreadRecord.update_project_for_discussion(self.name, self.project)

	def before_save(self):
		self.update_slug()
		self.update_tags()
		self.sanitize_content()
		self.update_backlinks()

	def sanitize_content(self):
		from gameplan.utils.sanitizer import sanitize_content

		self.content = remove_empty_trailing_paragraphs(self.content)
		self.content = sanitize_content(self.content)

	# Whitelisted Methods
	@frappe.whitelist(allow_guest=True, methods=["GET"])
	@with_stored_document
	def thread_reactions(self):
		"""Reactions on everything in this thread, for the thread page."""
		comments = frappe.get_all(
			"GP Comment",
			filters={"reference_doctype": self.doctype, "reference_name": str(self.name)},
			pluck="name",
		)
		polls = frappe.get_all("GP Poll", filters={"discussion": str(self.name)}, pluck="name")
		reactions = get_reactions_on({"GP Discussion": [self.name], "GP Comment": comments, "GP Poll": polls})
		if frappe.session.user == "Guest":
			return [
				frappe._dict({key: value for key, value in row.items() if key != "user"}) for row in reactions
			]
		from gameplan.guest_payload import for_guest

		return for_guest(reactions)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def track_visit(self):
		"""Mark this discussion and its notifications as read for the current user."""
		if frappe.flags.read_only:
			return

		# New system: Mark as read in GP Unread Record
		GPUnreadRecord.mark_discussion_as_read_for_user(self.name, frappe.session.user)

		# Keep old system for analytics/backward compatibility
		values = {"user": frappe.session.user, "discussion": str(self.name)}
		existing = frappe.db.get_value("GP Discussion Visit", values)
		if existing:
			visit = frappe.get_doc("GP Discussion Visit", existing)
			visit.last_visit = frappe.utils.now()
			visit.save(ignore_permissions=True)
		else:
			visit = frappe.get_doc(doctype="GP Discussion Visit")
			visit.update(values)
			visit.last_visit = frappe.utils.now()
			visit.insert(ignore_permissions=True)

		# also mark notifications as read
		GPNotification.clear_notifications(discussion=self.name)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def mark_as_unread(self):
		"""Mark this discussion as unread for the current user."""
		if frappe.flags.read_only:
			return

		GPUnreadRecord.mark_discussion_as_unread_for_user(self.name, frappe.session.user)

	@frappe.whitelist()
	@with_stored_document
	def get_revisions(self, fieldname: str = "content"):
		"""Return the edit history of `fieldname` (default: content) on this discussion."""
		frappe.get_doc(self.doctype, self.name).check_permission("read")
		return get_document_revisions(self.doctype, self.name, fieldname)

	@frappe.whitelist()
	@with_stored_document
	def get_reference_activities(self):
		"""Return "referenced this discussion" timeline rows whose source the caller can read."""
		activities = frappe.get_all(
			"GP Activity",
			filters={
				"reference_doctype": self.doctype,
				"reference_name": str(self.name),
				"action": "Discussion Referenced",
			},
			fields=["name", "user", "action", "data", "creation"],
		)
		if not activities:
			return []

		for activity in activities:
			activity.data = frappe.parse_json(activity.data)
		sources, visible_comments = _get_visible_sources(
			[activity.data["discussion"] for activity in activities],
			[activity.data["comment"] for activity in activities if activity.data.get("comment")],
		)

		visible = []
		for activity in activities:
			comment = activity.data.get("comment")
			if comment and str(comment) not in visible_comments:
				continue
			if source := sources.get(activity.data["discussion"]):
				activity.data.update(title=source.title, project=source.project)
				visible.append(activity)
		return visible

	@frappe.whitelist()
	@with_stored_document
	def get_backlinks(self):
		"""Return the discussions and replies that link here and that the caller can read."""
		rows = frappe.get_all(
			"GP Backlink", filters={"discussion": str(self.name)}, fields=["parent", "parenttype"]
		)
		posts = [str(row.parent) for row in rows if row.parenttype == "GP Discussion"]
		sources, visible_comments = _get_visible_sources(
			posts, [row.parent for row in rows if row.parenttype == "GP Comment"]
		)

		backlinks = []
		for comment in visible_comments.values():
			source = sources[str(comment.reference_name)]
			backlinks.append(
				frappe._dict(
					comment=comment.name,
					discussion=str(comment.reference_name),
					owner=comment.owner,
					creation=comment.creation,
					title=source.title,
					project=source.project,
				)
			)
		for name in posts:
			if source := sources.get(name):
				backlinks.append(
					frappe._dict(
						discussion=name,
						owner=source.owner,
						creation=source.creation,
						title=source.title,
						project=source.project,
					)
				)
		return sorted(backlinks, key=lambda b: b.creation, reverse=True)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def move_to_project(self, project: str | int):
		"""Move this discussion to another Space (`project`) and update both Spaces' counts."""
		return move_discussion(self, project)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def close_discussion(self):
		"""Close this discussion to new replies. No-op if it is already closed."""
		if self.closed_at:
			return
		self.closed_at = frappe.utils.now()
		self.closed_by = frappe.session.user
		self.log_activity("Discussion Closed")
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def reopen_discussion(self):
		"""Reopen this closed discussion. No-op if it is not closed."""
		if not self.closed_at:
			return
		self.closed_at = None
		self.closed_by = None
		self.log_activity("Discussion Reopened")
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def pin_discussion(self, pin_scope: Literal["Category", "Space"] = "Category"):
		"""Pin this discussion. `pin_scope` is "Category" (whole Community) or "Space"."""
		if self.pinned_at:
			return
		self.pinned_at = frappe.utils.now()
		self.pinned_by = frappe.session.user
		self.pin_scope = pin_scope
		self.log_activity("Discussion Pinned")
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def unpin_discussion(self):
		"""Unpin this discussion. No-op if it is not pinned."""
		if not self.pinned_at:
			return
		self.pinned_at = None
		self.pinned_by = None
		self.pin_scope = None
		self.log_activity("Discussion Unpinned")
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def highlight_comment(self, comment: str):
		self.check_can_highlight_comment()
		frappe.db.get_value(self.doctype, self.name, "name", for_update=True)
		reply = self.get_reply(comment)
		if reply.highlighted_at:
			return
		for current in frappe.get_all(
			"GP Comment",
			filters={
				"reference_doctype": self.doctype,
				"reference_name": str(self.name),
				"highlighted_at": ("is", "set"),
			},
			pluck="name",
		):
			self.clear_highlight(current)
		frappe.db.set_value(
			"GP Comment",
			comment,
			{"highlighted_by": frappe.session.user, "highlighted_at": frappe.utils.now()},
			update_modified=False,
		)
		self.log_activity(
			"Comment Highlighted", data={"comment": cstr(comment), "comment_owner": reply.owner}
		)
		# The write above skips the reply's hooks, so queue its author for Helper here.
		badges.queue(reply.owner)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def unhighlight_comment(self, comment: str):
		self.check_can_highlight_comment()
		frappe.db.get_value(self.doctype, self.name, "name", for_update=True)
		reply = self.get_reply(comment)
		if not reply.highlighted_at:
			return
		self.clear_highlight(comment)
		self.log_activity(
			"Comment Unhighlighted", data={"comment": cstr(comment), "comment_owner": reply.owner}
		)

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def add_bookmark(self):
		"""Bookmark this discussion for the current user."""
		if self.is_bookmarked_by_current_user():
			return
		frappe.new_doc("GP Bookmark", discussion=self.name, user=frappe.session.user).insert()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def remove_bookmark(self):
		"""Remove the current user's bookmark on this discussion."""
		bookmark = frappe.db.get_value("GP Bookmark", self.opening_post_bookmark_filters(), "name")
		if not bookmark:
			return
		frappe.get_doc("GP Bookmark", bookmark).delete()

	# Utility Methods
	def remove_all_bookmarks(self):
		"""Drop every user's bookmark of this discussion, not just the acting user's.

		`discussion` is a Link field, so a bookmark left behind by anyone else makes
		frappe's link check refuse the delete outright. The rows belong to other users
		(bookmark_has_permission scopes them), so this cascade runs privileged — it is a
		consequence of an already-authorised discussion delete.
		"""
		for name in frappe.get_all("GP Bookmark", filters={"discussion": str(self.name)}, pluck="name"):
			frappe.delete_doc("GP Bookmark", name, ignore_permissions=True)

	def remove_all_activities(self):
		"""Drop the discussion's activity log: closed, pinned, moved, renamed.

		Runs privileged, for the same reason as remove_all_bookmarks: it is a consequence of
		an already-authorised discussion delete. The generic cascade would check the role
		permission on GP Activity, and the Gameplan Guest role has no delete there. A guest
		could then not delete a discussion they started once anyone had closed or pinned it.
		"""
		for name in frappe.get_all(
			"GP Activity",
			filters={"reference_doctype": self.doctype, "reference_name": str(self.name)},
			pluck="name",
		):
			frappe.delete_doc("GP Activity", name, ignore_permissions=True)

	def is_bookmarked_by_current_user(self):
		"""Deliberately not named `is_bookmarked` — `as_dict` publishes an `is_bookmarked` key.

		That key is not a docfield, so when the client posts the dict back (desk save,
		`frappe.get_doc(json)`) `Document.update` sets it as a plain instance attribute. A
		method of the same name would be shadowed by that bool and the next `as_dict` would
		raise `TypeError: 'bool' object is not callable`.
		"""
		return bool(frappe.db.exists("GP Bookmark", self.opening_post_bookmark_filters()))

	def opening_post_bookmark_filters(self):
		return {"discussion": str(self.name), "user": frappe.session.user, "comment": ("is", "not set")}

	def check_can_highlight_comment(self):
		if not can_highlight_comment(frappe.session.user, self):
			frappe.throw(
				_("Only the author of this discussion can accept an answer."), frappe.PermissionError
			)

	def get_reply(self, comment):
		reply = frappe.db.get_value(
			"GP Comment",
			{
				"name": comment,
				"reference_doctype": self.doctype,
				"reference_name": str(self.name),
				"deleted_at": ("is", "not set"),
			},
			["owner", "highlighted_at"],
			as_dict=True,
		)
		if not reply:
			frappe.throw(_("This comment does not belong to this discussion"))
		return reply

	def clear_highlight(self, comment):
		frappe.db.set_value(
			"GP Comment",
			comment,
			{"highlighted_by": None, "highlighted_at": None},
			update_modified=False,
		)

	def get_highlighted_reply(self):
		reply = frappe.db.get_value(
			"GP Comment",
			{
				"reference_doctype": self.doctype,
				"reference_name": str(self.name),
				"deleted_at": ("is", "not set"),
				"highlighted_at": ("is", "set"),
			},
			["name", "owner", "content", "highlighted_by", "highlighted_at"],
			as_dict=True,
		)
		if not reply:
			return None
		return {
			"name": cstr(reply.name),
			"owner": reply.owner,
			"content": html_to_text_preview(reply.content.replace("><", "> <"), 500),
			"highlighted_by": reply.highlighted_by,
			"highlighted_at": reply.highlighted_at,
		}

	def update_slug(self):
		self.slug = url_safe_slug(self.title)

	def update_participants_count(self):
		# `reference_name` is text: a number would stop MariaDB using its index. Ask for distinct
		# authors instead of every reply's author, which grows with the thread.
		participants = set(
			frappe.db.get_all(
				"GP Comment",
				filters={"reference_doctype": self.doctype, "reference_name": str(self.name)},
				pluck="owner",
				distinct=True,
			)
		)
		participants.update(
			frappe.db.get_all("GP Poll", filters={"discussion": str(self.name)}, pluck="owner", distinct=True)
		)
		participants.add(self.owner)
		self.participants_count = len(participants)

	def update_last_post(self):
		def get_last_post(doctype, filters):
			return frappe.db.get_value(
				doctype,
				filters,
				["name", "creation", "owner"],
				order_by="creation desc",
				as_dict=True,
			)

		def update_last_post_fields(post_type, post_data):
			self.last_post_type = post_type
			self.last_post = post_data.name
			self.last_post_at = post_data.creation
			self.last_post_by = post_data.owner

		last_comment = get_last_post(
			"GP Comment", {"reference_doctype": self.doctype, "reference_name": str(self.name)}
		)
		last_poll = get_last_post("GP Poll", THREAD_POLLS | {"discussion": str(self.name)})

		if last_comment and last_poll:
			latest = last_comment if last_comment.creation > last_poll.creation else last_poll
			update_last_post_fields("GP Comment" if latest == last_comment else "GP Poll", latest)
		elif last_comment:
			update_last_post_fields("GP Comment", last_comment)
		elif last_poll:
			update_last_post_fields("GP Poll", last_poll)
		else:
			# Nothing left in the thread (the last reply was deleted): the discussion is its
			# own last post again. Without this the feed keeps sorting and attributing the
			# thread by a reply that no longer exists — `last_post` itself is nulled by the
			# delete cascade, but `last_post_at` / `last_post_by` would stay behind.
			self.last_post_type = None
			self.last_post = None
			self.last_post_at = self.creation
			self.last_post_by = self.owner

	def update_post_count(self):
		comments_count = frappe.db.count(
			"GP Comment", {"reference_doctype": self.doctype, "reference_name": str(self.name)}
		)
		polls_count = frappe.db.count("GP Poll", THREAD_POLLS | {"discussion": str(self.name)})
		self.comments_count = comments_count + polls_count

	def update_discussions_count(self):
		frappe.get_doc("GP Project", self.project).update_discussions_count()

	def log_title_update(self):
		if self.has_value_changed("title") and self.get_doc_before_save():
			self.log_activity(
				"Discussion Title Changed",
				data={"old_title": self.get_doc_before_save().title, "new_title": self.title},
			)


def _get_visible_sources(discussions, comments):
	live_comments = {}
	if comments:
		live_comments = {
			str(comment.name): comment
			for comment in frappe.get_list(
				"GP Comment",
				filters={
					"name": ["in", comments],
					"deleted_at": ["is", "not set"],
					"hidden_at": ["is", "not set"],
					"spam_removed_at": ["is", "not set"],
				},
				fields=["name", "reference_name", "owner", "creation"],
			)
		}

	names = {str(name) for name in discussions}
	names |= {str(comment.reference_name) for comment in live_comments.values()}
	sources = {}
	if names:
		sources = {
			str(discussion.name): discussion
			for discussion in frappe.get_list(
				"GP Discussion",
				filters={"name": ["in", list(names)]},
				fields=["name", "title", "project", "owner", "creation"],
			)
		}
	visible_comments = {
		name: comment for name, comment in live_comments.items() if str(comment.reference_name) in sources
	}
	return sources, visible_comments


def on_doctype_update():
	frappe.db.add_index("GP Discussion", ["project", "last_post_at"])
	# Removed discussions are rare: the moderator queue finds them through these.
	# One author's discussions, for checks such as "has this person posted in this Community".
	frappe.db.add_index("GP Discussion", ["owner", "project"], "author_discussions")
	frappe.db.add_index("GP Discussion", ["hidden_at"], "hidden_discussions")
	frappe.db.add_index("GP Discussion", ["spam_removed_at"], "spam_removed_discussions")


def move_discussion(discussion, project):
	if not project or project == discussion.project:
		return

	old_project = discussion.project
	discussion.project = project
	discussion.team = frappe.db.get_value("GP Project", project, "team")
	discussion.save()
	# update the discussion counts
	discussion.update_discussions_count()
	frappe.get_doc("GP Project", old_project).update_discussions_count()
	discussion.log_activity("Discussion Moved", data={"old_project": old_project, "new_project": project})
	return discussion


@frappe.whitelist(methods=["POST"])
def move_discussions(discussions: list[dict]):
	"""Move many discussions; each item is {"name", "project"}. Returns moved and failed lists."""
	if not discussions:
		return {"moved": [], "failed": [], "total": 0, "success_count": 0, "failure_count": 0}

	moved = []
	failed = []

	for item in discussions:
		if not isinstance(item, dict):
			failed.append(
				{
					"name": None,
					"error": "Discussion entry must be a dictionary with name and project fields",
				}
			)
			continue
		name = item.get("name")
		project = item.get("project")
		if not name or not project:
			missing = "name" if not name else "project"
			failed.append({"name": name, "error": f"Missing required field: {missing}"})
			continue
		try:
			doc = frappe.get_doc("GP Discussion", name)
			if not doc.has_permission("write"):
				raise frappe.PermissionError(f"You do not have write permission for discussion {name}")
			move_discussion(doc, project)
			moved.append(name)
		except Exception as exc:
			failed.append({"name": name, "error": str(exc)})

	return {
		"moved": moved,
		"failed": failed,
		"total": len(discussions),
		"success_count": len(moved),
		"failure_count": len(failed),
	}


def get_permission_query_conditions(user):
	return discussion_query_conditions(user)


def has_permission(doc, ptype="read", user=None):
	return content_has_permission(doc, ptype, user)
