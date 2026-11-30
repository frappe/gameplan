# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt


import frappe
from frappe.utils import get_fullname

from gameplan.permissions import get_content_project, users_who_can_view_content
from gameplan.utils import extract_mentions, extract_rich_quote_authors

EVERYONE_CHUNK = 500


class HasMentions:
	def notify_mentions(self):
		"""Notify the people this post mentions or quotes, and return them."""
		mentions_field = getattr(self, "mentions_field", None)
		if not mentions_field:
			return set()

		mentions = extract_mentions(self.get(mentions_field))
		authors = extract_rich_quote_authors(self.get(mentions_field))
		from gameplan.guest_payload import users_for_handles

		users = users_for_handles({mention.email for mention in mentions} | set(authors))
		notified_users = set()
		for mention in mentions:
			# Handle special "everyone" mention
			if mention.email == "_everyone_":
				self._notify_everyone_mention()
				continue

			user = users.get(mention.email, mention.email)
			self._notify_user(user, is_everyone=False)
			notified_users.add(user)
		self._notify_rich_quote_authors(authors, notified_users, users)
		return notified_users

	def _notify_rich_quote_authors(self, authors, notified_users, users):
		for author in authors:
			author = users.get(author, author)
			if author in notified_users:
				continue
			self._notify_user(author, is_everyone=False, notification_type="Rich Quote")
			notified_users.add(author)

	def _notify_everyone_mention(self):
		"""Notify the people who joined this post's space; a background job finds them and writes the rows."""
		frappe.enqueue(
			"gameplan.mixins.mentions.write_everyone_notifications",
			queue="long",
			doctype=self.doctype,
			name=str(self.name),
			enqueue_after_commit=True,
			now=frappe.in_test,
		)

	def _everyone_audience(self):
		"""The enabled Gameplan Admins and Members who joined this post's space and can view it.

		Guests and users without a Gameplan role are never included. Same rule as
		_can_notify (author excluded, no one who cannot view the content), resolved in
		bulk. The author is filtered out here, before the permission call:
		users_who_can_view_content answers only "who can see it", and the author
		trivially can.

		The audience is resolved in a fixed handful of set-based queries instead of
		asking can_view_content once per user: that form costs 2-3 queries each, so an
		@everyone on a 500-member site added ~1,500 queries.
		"""
		project = get_content_project(self)
		if not project:
			return []
		Member = frappe.qb.DocType("GP Member")
		User = frappe.qb.DocType("User")
		HasRole = frappe.qb.DocType("Has Role")
		users = (
			frappe.qb.from_(Member)
			.join(User)
			.on(User.name == Member.user)
			.join(HasRole)
			.on((HasRole.parent == Member.user) & (HasRole.parenttype == "User"))
			.select(Member.user)
			.distinct()
			.where(Member.parenttype == "GP Project")
			.where(Member.parent == project)
			.where(Member.user != self.owner)
			.where(User.enabled == 1)
			.where(HasRole.role.isin(["Gameplan Admin", "Gameplan Member"]))
			.run(pluck=True)
		)
		if not users:
			return []
		return users_who_can_view_content(sorted(users), self)

	def _can_notify(self, user_email):
		"""Nobody gets notified about their own post, or about content they cannot open.

		The mention autocomplete offers every active user and @everyone fans out to all
		of them, so both can address people outside the space. A notification row links
		the discussion/task and the bell shows its title, so notifying someone without
		access would leak that title and hand them a dead link.
		"""
		from gameplan.permissions import can_view_content

		if user_email == self.owner:
			return False
		# A mention or rich quote outlives the account it points at: delete the user (or
		# paste content quoting one) and the email stays in the HTML forever. None of the
		# permission checks below require the User row to exist, and GP Notification.to_user
		# is a Link — so without this the notification insert raises LinkValidationError and
		# takes the whole post save down with it.
		if not frappe.db.exists("User", user_email):
			return False
		return can_view_content(user_email, self)

	def _notify_user(self, user_email, is_everyone=False, notification_type="Mention"):
		"""Create a notification for a specific user, if they may be notified at all."""
		if not self._can_notify(user_email):
			return
		self._create_notification(user_email, is_everyone, notification_type)

	def _create_notification(self, user_email, is_everyone=False, notification_type="Mention"):
		"""Write the notification row. Callers must have cleared `user_email` first."""
		values = self._notification_target(notification_type)
		values.to_user = user_email

		# Skip if notification already exists
		if frappe.db.exists("GP Notification", values):
			return

		notification = frappe.get_doc(doctype="GP Notification")
		notification.message = self._get_notification_message(is_everyone, notification_type)
		notification.update(values)
		notification.insert(ignore_permissions=True)

	def _notification_target(self, notification_type):
		values = frappe._dict(from_user=self.owner, type=notification_type)

		if self.doctype == "GP Discussion":
			values.discussion = self.name
		elif self.doctype == "GP Task":
			values.task = self.name
			values.project = self.project
		elif self.doctype == "GP Comment":
			values.comment = self.name
			if self.reference_doctype == "GP Discussion":
				values.discussion = self.reference_name
			elif self.reference_doctype == "GP Task":
				values.task = self.reference_name
				values.project = frappe.db.get_value("GP Task", self.reference_name, "project")
		return values

	def _get_notification_message(self, is_everyone, notification_type):
		author = get_fullname(self.owner)
		post_label = "task" if self._is_task_context() else "post"
		if notification_type == "Rich Quote":
			return f"{author} quoted you in a {post_label}"
		if is_everyone:
			return f"{author} mentioned everyone in a {post_label}"
		return f"{author} mentioned you in a {post_label}"

	def _is_task_context(self):
		return "GP Task" in [self.doctype, self.get("reference_doctype")]


def write_everyone_notifications(doctype, name):
	"""Write the @everyone notifications of a post in chunks, skipping people who already have one."""
	from gameplan.gameplan.doctype.gp_unread_record.gp_unread_record import next_ids
	from gameplan.realtime import notify_notification_counts_refresh

	if not frappe.db.exists(doctype, name):
		return
	doc = frappe.get_doc(doctype, name)
	target = doc._notification_target("Mention")
	message = doc._get_notification_message(True, "Mention")
	now, owner = frappe.utils.now(), frappe.session.user
	fields = ["name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "read", "message"]
	fields += list(target)
	written = []
	audience = doc._everyone_audience()
	for start in range(0, len(audience), EVERYONE_CHUNK):
		chunk = audience[start : start + EVERYONE_CHUNK]
		have = set(
			frappe.get_all("GP Notification", filters={**target, "to_user": ("in", chunk)}, pluck="to_user")
		)
		users = [user for user in chunk if user not in have]
		if not users:
			continue
		ids = next_ids("GP Notification", len(users))
		frappe.db.bulk_insert(
			"GP Notification",
			[*fields, "to_user"],
			[
				(ids[i], owner, now, now, owner, 0, 0, 0, message, *target.values(), user)
				for i, user in enumerate(users)
			],
		)
		written += users
	notify_notification_counts_refresh(written)
