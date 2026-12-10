# Copyright (c) 2025, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Realtime events Gameplan publishes to the browser.

One function per event, and each event names *what changed* rather than what the client
should refetch — the client owns that decision. The previous `refetch_resource` helper
inverted this: it named a frappe-ui `createResource` cache key, so the server had to know
how the client stored its data. When the frontend moved to `useCall`/`useList` those keys
stopped resolving and every push became a silent no-op, with nothing to fail loudly.

Event names are mirrored by `GameplanSocketEvents` in frontend/src/socket.ts; renaming one
means changing both sides. Everything is published `after_commit` so a rolled-back request
never announces a change that did not happen. Frappe dedupes identical (event, message,
room) triples within a request, so publishing the same event twice for one user emits once.
"""

import frappe
from frappe import realtime
from frappe.query_builder.functions import Count

from gameplan.per_user_state import notification_criterion

# `realtime.publish_realtime` rather than the newer named helpers (`publish_to_user`,
# `publish_to_website`): those only exist on frappe develop, and Gameplan is also tested
# against v16, where importing them fails at module load. Going through the module object
# instead of importing the function also keeps `patch("frappe.realtime.publish_realtime")`
# effective in tests, since the lookup happens at call time.

# `gameplan:` namespaces these against frappe's own realtime events (`list_update`,
# `doc_update`, ...) and against other apps sharing the site.
UNREAD_COUNTS_CHANGED = "gameplan:unread_counts_changed"
# One broadcast for a large audience, instead of one event per user. It carries no data, so
# it reveals nothing; every open tab reloads its own counts after a random delay.
UNREAD_COUNTS_STALE = "gameplan:unread_counts_stale"
# More users than this are told with a broadcast.
BROADCAST_ABOVE = 200
NOTIFICATION_COUNT_CHANGED = "gameplan:notification_count_changed"
RESTRICTIONS_CHANGED = "gameplan:restrictions_changed"
USERS_CHANGED = "gameplan:users_changed"
MESSAGE_RECEIVED = "gameplan:message_received"
MESSAGES_READ = "gameplan:messages_read"
MESSAGES_SEEN = "gameplan:messages_seen"
MESSAGE_UPDATED = "gameplan:message_updated"
CONVERSATION_MUTED = "gameplan:conversation_muted"
CONVERSATION_CLEARED = "gameplan:conversation_cleared"


def notify_unread_counts_changed(users: str | list[str]):
	"""Tell each given user that their space and community unread counts moved."""
	if isinstance(users, str):
		users = [users]
	users = {user for user in users if user}
	if len(users) > BROADCAST_ABOVE:
		realtime.publish_realtime(UNREAD_COUNTS_STALE, room=realtime.get_website_room(), after_commit=True)
		return
	for user in users:
		realtime.publish_realtime(UNREAD_COUNTS_CHANGED, user=user, after_commit=True)


def notify_message_received(users: list[str], conversation: str, message: dict, unread: dict[str, int]):
	"""Hand a new direct message to each person in the conversation, with their unread total."""
	for user in users:
		realtime.publish_realtime(
			MESSAGE_RECEIVED,
			message={
				"conversation": conversation,
				"message": message,
				"unread_conversations": unread.get(user, 0),
			},
			user=user,
			after_commit=True,
		)


def notify_message_updated(users: list[str], conversation: str, message: dict):
	"""Hand an edited or deleted direct message to each person in the conversation."""
	for user in users:
		realtime.publish_realtime(
			MESSAGE_UPDATED,
			message={"conversation": conversation, "message": message},
			user=user,
			after_commit=True,
		)


def notify_conversation_muted(user: str, conversation: str, muted: int, unread_conversations: int):
	"""Tell a person's other tabs that they muted or unmuted a conversation, and their unread total."""
	realtime.publish_realtime(
		CONVERSATION_MUTED,
		message={
			"conversation": conversation,
			"muted": muted,
			"unread_conversations": unread_conversations,
		},
		user=user,
		after_commit=True,
	)


def notify_conversation_cleared(user: str, conversation: str, unread_conversations: int):
	"""Tell a person's other tabs that they deleted a conversation from their list, and their unread total."""
	realtime.publish_realtime(
		CONVERSATION_CLEARED,
		message={"conversation": conversation, "unread_conversations": unread_conversations},
		user=user,
		after_commit=True,
	)


def notify_messages_read(user: str, conversation: str | None, unread_conversations: int):
	"""Tell a person's other tabs that they read a conversation, or all of them when None."""
	realtime.publish_realtime(
		MESSAGES_READ,
		message={"conversation": conversation, "unread_conversations": unread_conversations},
		user=user,
		after_commit=True,
	)


def notify_messages_seen(users: list[str], conversation: str, seen: dict):
	"""Tell the others in a conversation how far one person has now read, and when."""
	for user in users:
		realtime.publish_realtime(
			MESSAGES_SEEN,
			message={"conversation": conversation, **seen},
			user=user,
			after_commit=True,
		)


def notify_notification_counts_refresh(users):
	"""Tell users to reload their notification list, after moderation changed what it shows.

	Each user's own count is one query, so thousands of users get one broadcast instead."""
	users = {user for user in users if user}
	if len(users) > BROADCAST_ABOVE:
		message = {"count": None, "force_refresh": True}
		realtime.publish_realtime(
			NOTIFICATION_COUNT_CHANGED, message=message, room=realtime.get_website_room(), after_commit=True
		)
		return
	for user in users:
		notify_notification_count_changed(user, force_refresh=True)


def notify_notification_count_changed(user: str, *, force_refresh=False):
	"""Tell one user that their unread notification count moved, and what it now is.

	The number rides along so a tab can recognise the echo of its own change: this event
	goes to every session of the user who caused it too, and a tab already showing that
	number has nothing left to do. Anything else is news.

	Time cannot make that call. Clicking a notification marks it read in the tab and, one
	navigation later, has the server clear the rest of that thread's notifications
	(`GPDiscussion.track_visit`), so any window wide enough to cover the echo also swallows
	the genuine count change arriving right behind it.
	"""
	message = {"count": unread_notification_count(user)}
	if force_refresh:
		# Moderation can change the read notification list without changing its unread count.
		message["force_refresh"] = True
	realtime.publish_realtime(
		NOTIFICATION_COUNT_CHANGED,
		message=message,
		user=user,
		after_commit=True,
	)


def unread_notification_count(user: str) -> int:
	"""How many unread notifications `user` has right now.

	Shared with `gameplan.api.unread_notifications`, which is what the badge fetches: the
	pushed number and the fetched one have to be counted the same way, or the client cannot
	compare them to tell an echo from a change.
	"""
	Notification = frappe.qb.DocType("GP Notification")
	rows = (
		frappe.qb.from_(Notification)
		.select(Count(Notification.name))
		.where(notification_criterion(user) & (Notification.read == 0))
	).run()
	return rows[0][0] if rows else 0


def notify_users_changed(profile: str):
	"""Tell every open session that one person's name, avatar or role changed.

	Broadcast rather than per-user on purpose: a profile edit changes what *other* people
	render, so telling only the editor — as the old `refetch_resource("Users")` call did,
	since it defaulted to the session user — leaves every other session stale.

	The *website* room, not the site room. Only System Users join the site room ("all"),
	and Gameplan members are Website Users, so a plain roomless broadcast would reach
	nobody here. Every socket joins the website room.
	"""
	realtime.publish_realtime(
		USERS_CHANGED,
		{"profile": profile},
		room=realtime.get_website_room(),
		after_commit=True,
	)
