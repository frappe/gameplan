# Copyright (c) 2026, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Following a discussion: a follower gets one inbox row for new replies in it.

Nothing here runs for a user who has not opted in. A user follows a discussion with the
bell on it, or by turning on "Follow discussions I start or reply to" in their settings.
"""

import frappe
from frappe.utils import get_fullname

from gameplan.permissions import users_who_can_view_content

SUBSCRIPTION = "GP Discussion Subscription"


def is_following(user: str, discussion: str) -> bool:
	return bool(frappe.db.get_value(SUBSCRIPTION, {"user": user, "discussion": discussion}, "following"))


def set_following(user: str, discussion: str, following: bool) -> None:
	if name := frappe.db.get_value(SUBSCRIPTION, {"user": user, "discussion": discussion}):
		frappe.db.set_value(SUBSCRIPTION, name, "following", int(following))
	else:
		frappe.get_doc(
			doctype=SUBSCRIPTION, user=user, discussion=discussion, following=int(following)
		).insert(ignore_permissions=True)


def follow_on_participation(user: str, discussion: str) -> None:
	"""Follow a discussion `user` started or replied to, if they asked for that and have not
	chosen for this discussion already."""
	if not frappe.db.get_value("GP User Profile", {"user": user}, "follow_discussions"):
		return
	if not frappe.db.exists(SUBSCRIPTION, {"user": user, "discussion": discussion}):
		set_following(user, discussion, True)


def notify_followers(comment, skip: set[str]) -> None:
	"""Tell the followers of `comment`'s discussion about it, except its author and anyone in
	`skip` (people the comment mentions already got a row for it)."""
	discussion = comment.reference_name
	followers = frappe.get_all(SUBSCRIPTION, filters={"discussion": discussion, "following": 1}, pluck="user")
	candidates = [user for user in followers if user != comment.owner and user not in skip]
	for user in users_who_can_view_content(candidates, comment):
		_notify(user, comment)


def _notify(user: str, comment) -> None:
	"""One unread row per discussion: later replies update it instead of adding rows."""
	discussion = comment.reference_name
	title = frappe.db.get_value("GP Discussion", discussion, "title")
	filters = {"to_user": user, "type": "Comment", "discussion": discussion, "read": 0}
	if name := frappe.db.get_value("GP Notification", filters, "name", for_update=True):
		doc = frappe.get_doc("GP Notification", name, for_update=True)
		since = frappe.db.get_value("GP Comment", doc.comment, "creation") or doc.creation
		count = frappe.db.count(
			"GP Comment",
			{
				"reference_doctype": "GP Discussion",
				"reference_name": discussion,
				"owner": ["!=", user],
				"creation": [">=", since],
			},
		)
		doc.message = f"{count} new replies in {title}"
	else:
		# `comment` is the first unread reply, so opening the row lands on it.
		doc = frappe.get_doc(doctype="GP Notification", comment=comment.name, **filters)
		doc.message = f"{get_fullname(comment.owner)} replied in {title}"
	doc.from_user = comment.owner
	doc.flags.ignore_permissions = True
	doc.save()
