# Copyright (c) 2023, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import hashlib
import hmac
from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import DATETIME_FORMAT, add_days, cint, cstr, flt, get_datetime, now_datetime
from frappe.utils.password import get_encryption_key

from gameplan.mixins.archivable import check_if_space_is_archived
from gameplan.mixins.reactions import HasReactions
from gameplan.permissions import (
	can_delete_content,
	can_view_content,
	content_has_permission,
	poll_query_conditions,
)
from gameplan.public_payload import for_viewer
from gameplan.utils.document import with_stored_document
from gameplan.visibility import is_anonymous_eligible_discussion, require_admin_to_publish

from .gp_poll_attributes import GPPollAttributes

ANONYMOUS_POLL_DAYS = 7


def poll_has_stopped(stopped_at, now=None) -> bool:
	"""Whether a poll with this `stopped_at` is closed at `now`.

	`stopped_at` is the instant the poll stops, not the last instant it runs: `stop_poll`
	stamps it with the current time, so if that exact microsecond still counted as open a
	vote could land after the stop was recorded. The boundary is therefore inclusive — at
	`stopped_at` the ballot is shut.

	This is the one place that rule is written down. `ongoing_polls_clause` is its query
	mirror for callers that must ask the database instead (the discussion feed), and
	TestFeedOngoingPolls.test_the_feed_and_the_ballot_close_at_the_same_instant pins the
	two together so they cannot drift apart again.
	"""
	if not stopped_at:
		return False
	return get_datetime(stopped_at) <= (now or frappe.utils.now_datetime())


def ongoing_polls_clause(Poll, now=None):
	"""Query-builder mirror of `poll_has_stopped`: the polls still open at `now`.

	A poll with no `stopped_at` runs until someone stops it, so it is always ongoing.
	SQLite compares datetimes as text, so `now` is rendered in the same format Frappe
	stored the column in — otherwise the two mirrors would part company on the
	microseconds, which is the exact boundary they exist to keep in step.
	"""
	now = now or frappe.utils.now_datetime()
	return Poll.stopped_at.isnull() | (Poll.stopped_at > now.strftime(DATETIME_FORMAT))


class GPPoll(HasReactions, Document, GPPollAttributes):
	"""A poll posted inside a discussion.

	The UI hangs the same Reactions component off it as it does off a discussion or a
	comment, so it mixes in HasReactions and notifies its author when another user
	reacts. The notification carries both the poll and its discussion for routing;
	HasReactions keeps its lookup distinct from the discussion's own reaction
	notification.
	"""

	on_delete_set_null = ["GP Discussion", "GP Notification"]

	def as_dict(self, *args, **kwargs):
		data = super().as_dict(*args, **kwargs)
		if self.anonymous and "votes" in data:
			stored = frappe.get_all(
				"GP Poll Vote",
				filters={"parenttype": "GP Poll", "parent": self.name},
				fields=[
					"name",
					"idx",
					"parent",
					"parentfield",
					"parenttype",
					"creation",
					"modified",
					"user",
					"option",
					"voter_tag",
				],
			)
			own = self.own_anonymous_vote(stored) if frappe.request else None
			if own:
				own.pop("voter_tag")
				own.update(doctype="GP Poll Vote", user=frappe.session.user)
			data["votes"] = [own] if own else []
		return for_viewer(self.doctype, data)

	def before_insert(self):
		self.check_if_discussion_is_closed()
		self.check_comment()
		self.check_opening_post()
		if self.stopped_at:
			self.check_end_time(self.stopped_at)
		elif self.anonymous:
			self.stopped_at = add_days(now_datetime(), ANONYMOUS_POLL_DAYS)
		if self.anonymous and self.multiple_answers:
			frappe.throw(_("Anonymous polls cannot allow multiple answers"))
		self.options = [d for d in self.options if d.title]
		self.set("votes", [])
		for option in self.options:
			option.title = option.title.strip()
			option.votes = 0
			option.percentage = 0
		# dont allow duplicate options
		options = [d.title for d in self.options]
		if len(set(options)) != len(options):
			frappe.throw(_("Duplicate options not allowed"))

	def check_if_discussion_is_closed(self):
		"""A poll is a post in the thread just like a comment, so a closed discussion
		refuses it too (GPComment.before_insert does the same). The UI hides the whole
		composer when a discussion is closed, which left this unenforced on the server.
		"""
		if not self.discussion:
			return
		if frappe.db.get_value("GP Discussion", self.discussion, "closed_at"):
			frappe.throw(_("Cannot add a poll to a closed discussion"))

	def check_comment(self):
		if not self.comment:
			return
		comment = frappe.db.get_value(
			"GP Comment", self.comment, ["reference_doctype", "reference_name", "owner"], as_dict=True
		)
		if comment.reference_doctype != "GP Discussion" or comment.reference_name != str(self.discussion):
			frappe.throw(_("A poll can only be attached to a comment in the same discussion"))
		if comment.owner != frappe.session.user:
			frappe.throw(_("You can only attach a poll to your own comment"), frappe.PermissionError)
		if frappe.db.exists("GP Poll", {"comment": self.comment}):
			frappe.throw(_("A comment can only have one poll"))

	def check_opening_post(self):
		if not self.opening_post:
			return
		if self.comment:
			frappe.throw(_("A poll is either in a comment or in the opening post"))
		if frappe.db.get_value("GP Discussion", self.discussion, "owner") != frappe.session.user:
			frappe.throw(_("You can only add a poll to your own discussion"), frappe.PermissionError)
		if frappe.db.exists("GP Poll", {"discussion": self.discussion, "opening_post": 1}):
			frappe.throw(_("A discussion's opening post can only have one poll"))

	def before_rename(self, old, new, merge=False):
		frappe.throw(_("Polls cannot be renamed or merged."), frappe.PermissionError)

	def validate(self):
		self.check_comment_unchanged()
		self.check_anonymous_end_time_kept()
		self.keep_stored_anonymous_votes()
		self.check_results_unchanged()
		before = self.get_doc_before_save()
		if before and self.has_value_changed("discussion"):
			require_admin_to_publish(
				is_anonymous_eligible_discussion(before.discussion),
				is_anonymous_eligible_discussion(self.discussion),
			)
		self.total_votes = len(self.votes)

	def check_comment_unchanged(self):
		before = self.get_doc_before_save()
		if not before:
			return
		if cstr(before.comment) != cstr(self.comment):
			frappe.throw(_("A poll cannot be moved to another comment"))
		if self.comment and cstr(before.discussion) != cstr(self.discussion):
			frappe.throw(_("A poll in a comment cannot be moved to another discussion"))
		if cint(before.opening_post) != cint(self.opening_post):
			frappe.throw(_("A poll cannot be moved in or out of the opening post"))
		if self.opening_post and cstr(before.discussion) != cstr(self.discussion):
			frappe.throw(_("A poll in an opening post cannot be moved to another discussion"))

	def check_anonymous_end_time_kept(self):
		if self.is_new() or not self.anonymous or self.stopped_at:
			return
		before = self.get_doc_before_save()
		if before is not None and before.stopped_at:
			frappe.throw(_("An anonymous poll must keep an end time"))

	def keep_stored_anonymous_votes(self):
		"""On a plain save of an anonymous poll, keep the stored vote rows over the client's copy."""
		if self.is_new() or self.flags.ignore_permissions or not self.anonymous:
			return
		before = self.get_doc_before_save()
		if before is not None:
			self.set("votes", [d.as_dict() for d in before.votes])

	def check_results_unchanged(self):
		"""Refuse a plain save that changes the vote rows or an option's counts.

		Results change only through `submit_vote` and `retract_vote`, which save with
		`ignore_permissions`. A plain save may still edit the title, add or remove
		options and stop the poll; a new option starts with no votes.
		"""
		if self.is_new() or self.flags.ignore_permissions:
			return
		before = self.get_doc_before_save()
		if before is None:
			return
		stored_counts = {d.name: (cint(d.votes), flt(d.percentage)) for d in before.options}
		votes_changed = [(d.user, d.option, d.voter_tag) for d in self.votes] != [
			(d.user, d.option, d.voter_tag) for d in before.votes
		]
		counts_changed = any(
			(cint(d.votes), flt(d.percentage)) != stored_counts.get(d.name, (0, 0)) for d in self.options
		)
		if votes_changed or counts_changed:
			frappe.throw(_("Poll results change only through voting"), frappe.PermissionError)

	def after_insert(self):
		self.update_discussion_meta()

	def on_trash(self):
		self.remove_all_reactions()

	def after_delete(self):
		if self.flags.from_gameplan_delete_cascade == "GP Discussion":
			# The discussion is being deleted and we are one of its children. Refreshing
			# its counters is pointless, and `track_visit` would insert a fresh GP
			# Discussion Visit row — the cascade sweeps those *before* it reaches the
			# polls, so the new row survives and trips the parent's link check.
			return
		self.update_discussion_meta()

	def update_discussion_meta(self):
		# Only a poll posted on its own is a post in the thread.
		if not self.discussion or self.comment or self.opening_post:
			return
		discussion = frappe.get_doc("GP Discussion", self.discussion)
		discussion.update_last_post()
		discussion.update_post_count()
		discussion.update_participants_count()
		discussion.save(ignore_permissions=True)
		# track_visit reloads the stored discussion, so save the counters first.
		discussion.track_visit()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def submit_vote(self, option: str):
		"""Vote for the option titled `option`. Replaces the earlier vote on single-answer polls."""
		self.check_can_participate()
		check_if_space_is_archived(self, action="vote in", content_type="polls")
		self.check_if_stopped()
		selected = self.get_option(option)

		if self.anonymous:
			own = self.own_anonymous_vote()
			if own and (not own.voter_tag or own.option == selected.title):
				return
			if own:
				self.move_anonymous_count(own.option, -1)
				own.option = selected.title
			else:
				self.append(
					"votes",
					{"voter_tag": _voter_tag(self.name, frappe.session.user), "option": selected.title},
				)
			self.move_anonymous_count(selected.title, 1)
		else:
			if self.has_voted(option=selected.title):
				# Already this voter's answer for this option. On a multiple-answer poll
				# the way to undo an answer is retract_vote, not a second submit.
				return
			if not self.multiple_answers:
				# One answer per voter, but a voter may change their mind: the new answer
				# replaces the previous one rather than being ignored.
				self.votes = [d for d in self.votes if d.user != frappe.session.user]
			self.append("votes", {"user": frappe.session.user, "option": selected.title})

		self.update_tallies()
		self.save_after_voting()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def retract_vote(self, option: str | None = None):
		"""Remove the current user's vote for `option`, or all their votes if omitted."""
		self.check_can_participate()
		check_if_space_is_archived(self, action="retract votes from", content_type="polls")
		self.check_if_stopped()
		if self.anonymous:
			own = self.own_anonymous_vote()
			if not own:
				return
			if not own.voter_tag:
				frappe.throw(_("This vote was cast before anonymous votes could be retracted"))
			if option is not None and own.option != option:
				return
			self.move_anonymous_count(own.option, -1)
			self.votes = [d for d in self.votes if d is not own]
		else:
			user = frappe.session.user
			self.votes = [
				d for d in self.votes if not (d.user == user and (option is None or d.option == option))
			]
		self.update_tallies()
		self.save_after_voting()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def stop_poll(self):
		"""Close this poll to new votes. Only the owner or an admin can stop it."""
		self.check_can_end(action="stop")
		self.stopped_at = frappe.utils.now()
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def schedule_end(self, ends_at: str | datetime):
		"""Close this poll to new votes at `ends_at` (site time). Only the owner or an admin can."""
		self.check_can_end(action="change the end time of")
		self.check_if_stopped()
		self.check_end_time(ends_at)
		self.stopped_at = get_datetime(ends_at)
		self.save()

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def unschedule_end(self):
		"""Remove this poll's end time, so it runs until someone stops it. Not on an anonymous poll."""
		self.check_can_end(action="change the end time of")
		self.check_if_stopped()
		self.stopped_at = None
		self.save()

	def check_can_end(self, *, action):
		"""Refuse unless the user may end this poll. `action` names what they tried, as in "stop"."""
		if not can_delete_content(frappe.session.user, self):
			frappe.throw(
				_("Only the owner or an admin can {0} the poll").format(action), frappe.PermissionError
			)
		check_if_space_is_archived(self, action=action, content_type="polls")

	def check_end_time(self, ends_at):
		if poll_has_stopped(ends_at):
			frappe.throw(_("The poll's end time must be in the future"))

	def save_after_voting(self):
		"""Persist a vote without requiring write access to the poll itself.

		Voting is participation, like reacting: the gate is `check_can_participate`, and
		the vote methods only ever touch the acting user's own vote row plus the derived
		tallies. A plain `save()` would instead ask for `write`, which a guest only holds
		while nothing changed — that check exists to stop a non-editor rewriting a poll's
		title or options, and it must keep doing so.

		Skipping that check is correct because `with_stored_document` rebuilds the poll
		from storage before the vote method runs, so this save carries only the
		server-computed vote rows and tallies.
		"""
		self.flags.hide_voter = self.anonymous
		self.save(ignore_permissions=True)

	def set_user_and_timestamp(self):
		super().set_user_and_timestamp()
		if self.flags.hide_voter:
			self.modified_by = self.owner
			for d in self.get_all_children():
				d.owner = d.modified_by = self.owner

	def notify_update(self):
		if not self.flags.hide_voter:
			return super().notify_update()
		frappe.publish_realtime(
			"doc_update",
			{"modified": self.modified, "doctype": self.doctype, "name": self.name},
			doctype=self.doctype,
			docname=self.name,
			after_commit=True,
		)
		frappe.publish_realtime(
			"list_update", {"doctype": self.doctype, "name": self.name}, after_commit=True
		)

	def check_can_participate(self):
		if not can_view_content(frappe.session.user, self):
			frappe.throw(_("You do not have access to this poll"), frappe.PermissionError)

	def get_option(self, title):
		for option in self.options:
			if option.title == title:
				return option
		frappe.throw(_("{0} is not an option in this poll").format(title))

	def has_voted(self, option=None, user=None):
		user = user or frappe.session.user
		return any(d.user == user and (option is None or d.option == option) for d in self.votes)

	def own_anonymous_vote(self, rows=None):
		user = frappe.session.user
		tag = _voter_tag(self.name, user)
		return next(
			(
				d
				for d in (self.votes if rows is None else rows)
				if d.get("voter_tag") == tag or (d.get("user") == user and not d.get("voter_tag"))
			),
			None,
		)

	def move_anonymous_count(self, title, change):
		option = next((d for d in self.options if d.title == title), None)
		if option:
			option.votes = max((option.votes or 0) + change, 0)

	def update_tallies(self):
		"""Recompute the derived counts from the vote rows.

		`total_votes` counts vote rows, so on a multiple-answer poll it counts answers
		rather than voters — which is what the UI labels "N answers from M people".

		A percentage answers "how many of the people who voted chose this?", so it is a
		share of the *voters*, not of the answer rows. On a single-answer poll those are
		the same number. On a multiple-answer poll they are not, and dividing by the
		rows would report a two-option voter as 50/50 when they in fact picked both;
		the shares add up to more than 100% instead, which is how "select all that
		apply" results are read everywhere else.
		"""
		self.total_votes = len(self.votes)
		if not self.anonymous:
			# Anonymous votes cast before voter tags have no option, so anonymous
			# per-option counters are moved as votes change and not recomputed here.
			for option in self.options:
				option.votes = len([d for d in self.votes if d.option == option.title])
		voters = self.count_voters()
		for option in self.options:
			option.percentage = flt((option.votes or 0) * 100 / voters, 2) if voters else 0

	def count_voters(self):
		"""How many distinct people have voted. One vote row per voter, except on a
		multiple-answer poll, where a voter has one row per option they picked."""
		return len({d.voter_tag or d.user for d in self.votes})

	def check_if_stopped(self):
		if poll_has_stopped(self.stopped_at):
			frappe.throw(_("Poll has ended"))


def _voter_tag(poll, user):
	# Keyed on the site's encryption key. If that key changes, tags made before the change no
	# longer match: those voters lose their tick, cannot retract, and can vote again. New anonymous
	# polls always get an end time, so this only affects polls still open at the change.
	message = f"gp-poll-vote:{poll}:{user}".encode()
	return hmac.new(get_encryption_key().encode(), message, hashlib.sha256).hexdigest()


def get_permission_query_conditions(user):
	return poll_query_conditions(user)


def has_permission(doc, ptype="read", user=None):
	return content_has_permission(doc, ptype, user)
