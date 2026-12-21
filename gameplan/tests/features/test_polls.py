# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Polls: casting and retracting votes, stopping a poll, and who may do either.

A poll is content that lives inside a discussion, so it takes that discussion's space
for access: everyone who can reach the space may vote, and nobody else can even see it.
Voting itself is participation (like reacting), which is why the vote methods are the
gate rather than the `write` permission — see GPPoll.save_after_voting. That save skips
permissions, so the methods first rebuild all poll state from storage
(`with_stored_document`); `test_vote_methods_discard_tampered_fields` locks that.

The other half of that rule is that a poll's ballot and lifecycle belong to its author:
`write` alone must not let another member stop a poll or rewrite its votes, whether they
go through `stop_poll` or straight at the document —
`test_only_the_author_and_moderators_can_save_a_poll` locks that.
"""

import hashlib
import html
import json
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

import frappe
import frappe.utils.data
from frappe.client import set_value
from frappe.integrations.doctype.webhook.webhook import get_webhook_data
from frappe.utils import add_days, get_datetime, now_datetime, set_request

from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
)
from gameplan.visibility import VISIBILITY_MEMBER_ACCESS

# A fixed instant to stop a poll at. Far enough ahead that the real clock never reaches
# it, so a test that forgets to freeze the clock fails instead of passing by accident.
STOP_INSTANT = get_datetime("2099-01-01 09:00:00.500000")

THUMBS_UP = "👍"


@contextmanager
def web_request():
	set_request(method="GET", path="/")
	try:
		yield
	finally:
		del frappe.local.request


@contextmanager
def frozen_clock(instant):
	"""Hold the whole request at `instant`.

	A poll closes on a microsecond boundary, and a test that waited for real time to
	pass could only ever observe one side of it. `frappe.utils` re-exports
	`now_datetime` under its own name, so both that binding and the definition in
	`frappe.utils.data` (which `frappe.utils.now` calls) have to be replaced before
	every reader of the clock agrees on where the boundary is.
	"""
	with (
		patch.object(frappe.utils, "now_datetime", return_value=instant),
		patch.object(frappe.utils.data, "now_datetime", return_value=instant),
	):
		yield


def poll_block(title="Lunch?", options=("Pizza", "Salad"), **settings):
	draft = {"title": title, "options": [{"title": option} for option in options], **settings}
	return f'<div data-type="poll" data-poll-draft="{html.escape(json.dumps(draft))}"></div>'


def stamped_block(poll):
	return f'<div data-type="poll" data-poll="{poll}"></div>'


class PollTestCase(GameplanTestCase):
	"""One public space with a discussion, and a poll in it owned by `member`."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Poll Community", members=[self.member, self.second_member])
		self.space = create_space("Poll Space", self.community)
		self.discussion = create_discussion("Poll thread", self.space, owner=self.member)

	def poll(self, **kwargs):
		kwargs.setdefault("owner", self.member)
		return create_poll("Ship on Friday?", self.discussion, **kwargs)

	def option(self, poll, title):
		return next(option for option in poll.options if option.title == title)

	def vote(self, poll, user, option):
		with self.as_user(user):
			poll.submit_vote(option)
		poll.reload()
		return poll

	def retract(self, poll, user, **kwargs):
		with self.as_user(user):
			poll.retract_vote(**kwargs)
		poll.reload()
		return poll

	def stop(self, poll, user):
		with self.as_user(user):
			poll.stop_poll()
		poll.reload()
		return poll

	def ballots(self, poll):
		return sorted((v.user, v.option) for v in poll.votes)

	def assert_tally(self, poll, total, **options):
		"""`options` maps an option title to its (votes, percentage)."""
		self.assertEqual(poll.total_votes, total)
		for title, (votes, percentage) in options.items():
			with self.subTest(option=title):
				self.assertEqual(self.option(poll, title).votes, votes)
				self.assertEqual(self.option(poll, title).percentage, percentage)

	def make_community_admin(self, user):
		community = frappe.get_doc("GP Team", self.community.name)
		community.get_member(user.name).is_admin = 1
		community.save(ignore_permissions=True)


class TestPollVoting(PollTestCase):
	def test_single_answer_voting_changing_and_retracting(self):
		poll = self.poll()

		self.vote(poll, self.second_member, "Yes")
		self.assertEqual(self.ballots(poll), [(self.second_member.name, "Yes")])
		self.assert_tally(poll, 1, Yes=(1, 100), No=(0, 0))

		self.vote(poll, self.member, "No")
		self.assert_tally(poll, 2, Yes=(1, 50), No=(1, 50))

		# Repeating the same answer changes nothing.
		self.vote(poll, self.member, "No")
		self.assert_tally(poll, 2, Yes=(1, 50), No=(1, 50))

		# A voter may change their mind: one answer per voter, and it is the latest one.
		# The other voters are left alone.
		self.vote(poll, self.member, "Yes")
		self.assertEqual(
			self.ballots(poll), sorted([(self.member.name, "Yes"), (self.second_member.name, "Yes")])
		)
		self.assert_tally(poll, 2, Yes=(2, 100), No=(0, 0))

		# Retracting removes only the caller's vote, and without a vote it is a no-op.
		self.retract(poll, self.second_member)
		self.assertEqual(self.ballots(poll), [(self.member.name, "Yes")])
		self.assert_tally(poll, 1, Yes=(1, 100), No=(0, 0))
		self.retract(poll, self.second_member)
		self.assertEqual(poll.total_votes, 1)

		self.retract(poll, self.member)
		self.assertEqual(poll.votes, [])
		self.assert_tally(poll, 0, Yes=(0, 0), No=(0, 0))

	def test_invalid_votes_and_poll_settings_are_rejected(self):
		poll = self.poll()
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.submit_vote("Maybe")
		poll.reload()
		self.assertEqual(poll.total_votes, 0)
		self.assertEqual(poll.votes, [])

		with self.assertRaises(frappe.ValidationError):
			create_poll("Dupes", self.discussion, options=("Yes", "Yes"))
		with self.assertRaisesRegex(frappe.ValidationError, "Anonymous polls cannot allow multiple answers"):
			self.poll(anonymous=1, multiple_answers=1)

	def test_multiple_answer_poll(self):
		"""`multiple_answers` lifts the one-vote guard to one vote per user *per option*.

		A percentage answers "how many of the people who voted picked this?", so it is a
		share of the voters, not of the answer rows. On a multiple-answer poll the shares
		can therefore add up to more than 100% — the standard for "select all that apply"
		— and they read against the UI's own label, "N answers from M people".
		"""
		poll = self.poll(multiple_answers=1, options=("Yes", "No", "Later"))

		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "Later")
		self.assertEqual(self.ballots(poll), [(self.member.name, "Later"), (self.member.name, "Yes")])
		# The only voter picked both, so both are at 100% of the people who voted.
		self.assert_tally(poll, 2, Yes=(1, 100), Later=(1, 100), No=(0, 0))

		# A repeat vote for the same option is ignored.
		self.vote(poll, self.member, "Yes")
		self.assertEqual(poll.total_votes, 2)

		# Three answers from two people: everyone picked "Yes", half also picked "Later".
		self.vote(poll, self.second_member, "Yes")
		self.assert_tally(poll, 3, Yes=(2, 100), Later=(1, 50), No=(0, 0))

		self.retract(poll, self.member, option="Yes")
		self.assertEqual(
			self.ballots(poll), sorted([(self.member.name, "Later"), (self.second_member.name, "Yes")])
		)
		self.assert_tally(poll, 2, Yes=(1, 50), Later=(1, 50))

		# Retracting without an option drops every answer of the caller.
		self.vote(poll, self.member, "No")
		self.retract(poll, self.member)
		self.assertEqual(self.ballots(poll), [(self.second_member.name, "Yes")])
		self.assert_tally(poll, 1, Yes=(1, 100), No=(0, 0), Later=(0, 0))


class TestAnonymousPoll(PollTestCase):
	def add_untagged_vote(self, poll, user, option):
		poll.append("votes", {"user": user.name})
		self.option(poll, option).votes += 1
		poll.update_tallies()
		poll.save(ignore_permissions=True)
		poll.reload()

	def test_anonymous_vote_stores_a_tag_and_the_choice_but_not_the_voter(self):
		poll = self.poll(anonymous=1)

		self.vote(poll, self.second_member, "Yes")

		self.assertEqual(poll.total_votes, 1)
		[vote] = poll.votes
		self.assertIsNone(vote.user)
		self.assertEqual(vote.option, "Yes")
		self.assertEqual(len(vote.voter_tag), 64)
		self.assertEqual(self.option(poll, "Yes").votes, 1)
		self.assertEqual(self.option(poll, "Yes").percentage, 100)

	def test_the_tag_is_keyed_and_differs_per_poll(self):
		first = self.poll(anonymous=1)
		second = self.poll(anonymous=1)
		self.vote(first, self.second_member, "Yes")
		self.vote(second, self.second_member, "Yes")

		plain = hashlib.sha256(f"gp-poll-vote:{first.name}:{self.second_member.name}".encode()).hexdigest()
		self.assertNotEqual(first.votes[0].voter_tag, plain)
		self.assertNotEqual(first.votes[0].voter_tag, second.votes[0].voter_tag)

	def test_voting_again_changes_an_anonymous_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")

		self.vote(poll, self.member, "No")

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([v.option for v in poll.votes], ["No"])
		self.assertEqual(self.option(poll, "Yes").votes, 0)
		self.assertEqual(self.option(poll, "No").votes, 1)
		self.assertEqual(self.option(poll, "No").percentage, 100)

	def test_an_anonymous_vote_can_be_retracted_and_cast_again(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.votes, [])
		self.assertEqual(poll.total_votes, 0)
		self.assertEqual(self.option(poll, "Yes").votes, 0)

		self.vote(poll, self.member, "No")
		self.assertEqual(self.option(poll, "No").votes, 1)

	def test_retracting_an_option_you_did_not_pick_keeps_your_anonymous_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.member):
			poll.retract_vote("No")
			poll.reload()
			self.assertEqual([v.option for v in poll.votes], ["Yes"])
			self.assertEqual(self.option(poll, "Yes").votes, 1)

			poll.retract_vote("Yes")
			poll.reload()
			self.assertEqual(poll.votes, [])

	def test_a_poll_cannot_switch_between_anonymous_and_named(self):
		for anonymous in (0, 1):
			with self.subTest(anonymous=anonymous), self.as_user(self.member):
				poll = self.poll(anonymous=anonymous)
				self.vote(poll, self.member, "Yes")
				poll.anonymous = 1 - anonymous
				with self.assertRaises(frappe.CannotChangeConstantError):
					poll.save()

	def test_one_voter_cannot_retract_another_voters_anonymous_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.second_member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual(self.option(poll, "Yes").votes, 1)

	def test_saving_an_anonymous_vote_does_not_record_the_voter(self):
		poll = self.poll(anonymous=1)

		self.vote(poll, self.second_member, "Yes")

		self.assertEqual(poll.modified_by, self.member.name)
		for row in poll.votes + poll.options:
			self.assertEqual(row.modified_by, self.member.name)
			self.assertEqual(row.owner, self.member.name)

	def test_anonymous_voting_does_not_broadcast_the_voter(self):
		poll = self.poll(anonymous=1)

		with (
			patch.object(frappe, "publish_realtime") as publish,
			patch("frappe.realtime.publish_realtime") as realtime_publish,
		):
			self.vote(poll, self.second_member, "Yes")
			self.vote(poll, self.second_member, "No")
			with self.as_user(self.second_member):
				poll.retract_vote()

		calls = publish.call_args_list + realtime_publish.call_args_list
		self.assertIn("list_update", [call.args[0] for call in publish.call_args_list])
		for call in calls:
			self.assertNotIn(self.second_member.name, repr(call))

	def test_a_vote_from_before_voter_tags_still_counts_but_is_final(self):
		poll = self.poll(anonymous=1)
		self.add_untagged_vote(poll, self.second_member, "Yes")

		self.vote(poll, self.second_member, "No")
		self.assertEqual(self.option(poll, "Yes").votes, 1)
		self.assertEqual(self.option(poll, "No").votes, 0)

		with self.as_user(self.second_member), self.assertRaises(frappe.ValidationError):
			poll.retract_vote()

	def test_a_member_receives_only_their_own_anonymous_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.second_member), web_request():
			votes = poll.as_dict()["votes"]
		self.assertEqual([(v.user, v.option) for v in votes], [(self.second_member.name, "No")])
		self.assertEqual((votes[0].doctype, votes[0].parent), ("GP Poll Vote", str(poll.name)))
		self.assertTrue(votes[0].name)
		self.assertNotIn("voter_tag", votes[0])

		with self.as_user(self.admin), web_request():
			self.assertEqual(frappe.get_doc("GP Poll", poll.name).as_dict()["votes"], [])

	def test_a_webhook_does_not_send_the_voters_choice(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.second_member, "No")
		webhook = frappe._dict(webhook_data=[frappe._dict(key="votes", fieldname="votes")])

		with self.as_user(self.second_member):
			self.assertEqual(get_webhook_data(poll, webhook), {"votes": []})

	def test_reading_the_poll_through_the_api_keeps_your_own_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.second_member), web_request():
			doc = frappe.get_doc("GP Poll", poll.name)
			doc.apply_fieldlevel_read_permissions()
			data = doc.as_dict()

		self.assertEqual([(v.user, v.option) for v in data["votes"]], [(self.second_member.name, "No")])
		self.assertEqual(data["total_votes"], 1)

	def test_list_queries_never_return_voter_tags(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.second_member, "Yes")

		with self.as_user(self.member):
			rows = frappe.get_list(
				"GP Poll",
				fields=["name", "votes.voter_tag", "`tabGP Poll Vote`.voter_tag as tag"],
				filters={"name": poll.name},
			)

		self.assertTrue(rows)
		for row in rows:
			self.assertIsNone(row.get("voter_tag"))
			self.assertIsNone(row.get("tag"))

	def test_a_named_poll_still_shows_every_vote(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.second_member):
			votes = poll.as_dict()["votes"]
		self.assertEqual(len(votes), 2)

	def test_saving_a_client_copy_of_an_anonymous_poll_keeps_every_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.member):
			copy = frappe.get_doc(poll.as_dict())
			copy.title = "Renamed"
			copy.save()

		poll.reload()
		self.assertEqual(poll.title, "Renamed")
		self.assertEqual(sorted(v.option for v in poll.votes), ["No", "Yes"])
		self.assertTrue(all(v.voter_tag and not v.user for v in poll.votes))

	def test_old_and_new_anonymous_votes_count_one_voter_each(self):
		poll = self.poll(anonymous=1)
		self.add_untagged_vote(poll, self.second_member, "Yes")

		self.vote(poll, self.member, "No")

		self.assertEqual(poll.total_votes, 2)
		self.assertEqual(self.option(poll, "Yes").percentage, 50)
		self.assertEqual(self.option(poll, "No").percentage, 50)


class TestStoppingAPoll(PollTestCase):
	def test_the_owner_and_admins_can_stop_a_poll_and_nobody_else(self):
		for user in (self.second_member, self.outsider):
			poll = self.poll()
			with self.subTest(user=user.name):
				with self.as_user(user), self.assertRaises(frappe.PermissionError):
					poll.stop_poll()
				poll.reload()
				self.assertIsNone(poll.stopped_at)

		for label, user in (("owner", self.member), ("global admin", self.admin)):
			with self.subTest(label):
				self.assertIsNotNone(self.stop(self.poll(), user).stopped_at)

		self.make_community_admin(self.second_member)
		self.assertIsNotNone(self.stop(self.poll(), self.second_member).stopped_at)

	def test_a_stopped_poll_refuses_votes_and_retractions(self):
		poll = self.vote(self.poll(), self.member, "Yes")
		self.stop(poll, self.member)

		with self.as_user(self.second_member), self.assertRaises(frappe.ValidationError):
			poll.submit_vote("Yes")
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.retract_vote()
		poll.reload()
		self.assertEqual(self.ballots(poll), [(self.member.name, "Yes")])

		# A poll set to end later still accepts votes.
		later = self.poll()
		frappe.db.set_value("GP Poll", later.name, "stopped_at", add_days(now_datetime(), 1))
		later.reload()
		self.assertEqual(self.vote(later, self.second_member, "Yes").total_votes, 1)

	def test_the_stop_instant_is_the_first_closed_moment(self):
		"""`stopped_at` names the moment the poll stops, not the last moment it runs.

		`stop_poll` stamps it with the current time, so if that exact microsecond still
		counted as open a vote could land after the stop was recorded. The boundary is
		therefore inclusive, and the discussion feed reads the same rule — see
		TestDiscussionFeed.test_the_feed_and_the_ballot_close_at_the_same_instant.
		"""
		poll = self.poll()
		frappe.db.set_value("GP Poll", poll.name, "stopped_at", STOP_INSTANT, update_modified=False)
		poll.reload()

		# The other side of the same boundary: closing it one tick early would end every
		# poll before the instant it advertises.
		with frozen_clock(STOP_INSTANT - timedelta(microseconds=1)), self.as_user(self.second_member):
			poll.submit_vote("Yes")

		with frozen_clock(STOP_INSTANT):
			with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
				poll.submit_vote("Yes")
			with self.as_user(self.second_member), self.assertRaises(frappe.ValidationError):
				poll.retract_vote()

		poll.reload()
		self.assertEqual(self.ballots(poll), [(self.second_member.name, "Yes")])

	def test_the_owner_sets_moves_and_removes_the_end_time(self):
		poll = self.poll()
		with self.as_user(self.member):
			poll.schedule_end("2099-01-01 09:00:00")
			poll.schedule_end("2099-01-02 09:00:00")
		poll.reload()
		self.assertEqual(get_datetime(poll.stopped_at), get_datetime("2099-01-02 09:00:00"))
		self.vote(poll, self.second_member, "Yes")

		with frozen_clock(get_datetime("2099-01-02 09:00:00")), self.as_user(self.second_member):
			with self.assertRaises(frappe.ValidationError):
				poll.submit_vote("No")

		with self.as_user(self.member):
			poll.unschedule_end()
		poll.reload()
		self.assertIsNone(poll.stopped_at)
		self.assertEqual(poll.total_votes, 1)

		# A past end time is refused.
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.schedule_end(add_days(now_datetime(), -1))
		poll.reload()
		self.assertIsNone(poll.stopped_at)

	def test_only_the_owner_changes_the_end_time_of_an_open_poll(self):
		poll = self.poll()
		refused = r"Only the owner or an admin can change the end time of the poll"
		with self.as_user(self.second_member):
			with self.assertRaisesRegex(frappe.PermissionError, refused):
				poll.schedule_end("2099-01-01 09:00:00")
			with self.assertRaisesRegex(frappe.PermissionError, refused):
				poll.unschedule_end()

		# An ended poll cannot be reopened, not even by its owner.
		with self.as_user(self.member):
			poll.stop_poll()
			with self.assertRaises(frappe.ValidationError):
				poll.schedule_end("2099-01-01 09:00:00")
			with self.assertRaises(frappe.ValidationError):
				poll.unschedule_end()
		poll.reload()
		self.assertIsNotNone(poll.stopped_at)

	def test_a_poll_in_an_archived_space_is_readable_but_frozen(self):
		poll = self.vote(self.poll(), self.second_member, "Yes")
		self.space.reload()
		self.space.archive()

		with self.as_user(self.second_member):
			readable = frappe.get_doc("GP Poll", poll.name)
			# frappe.get_doc runs no permission check of its own, so ask for one.
			readable.check_permission("read")
		self.assertEqual(readable.title, "Ship on Friday?")

		for user, action, attempt in (
			(self.outsider, "vote in polls", lambda: poll.submit_vote("Yes")),
			(self.second_member, "retract votes from polls", lambda: poll.retract_vote()),
			(self.member, "stop polls", lambda: poll.stop_poll()),
		):
			message = rf"Space Poll Space is archived\. Cannot {action}\."
			with self.subTest(action), self.as_user(user):
				with self.assertRaisesRegex(frappe.ValidationError, message):
					attempt()

		poll.reload()
		self.assertEqual(self.ballots(poll), [(self.second_member.name, "Yes")])
		self.assertIsNone(poll.stopped_at)


class TestAnonymousPollEndTime(PollTestCase):
	"""An anonymous poll always has an end time, so a changed encryption key cannot reopen old votes."""

	def test_an_anonymous_poll_ends_in_a_week_by_default(self):
		poll = self.poll(anonymous=1)

		week = add_days(now_datetime(), 7)
		self.assertLess(abs((get_datetime(poll.stopped_at) - week).total_seconds()), 60)

	def test_an_anonymous_poll_keeps_the_end_time_it_was_given(self):
		poll = frappe.get_doc(
			doctype="GP Poll",
			title="Ship on Friday?",
			discussion=self.discussion.name,
			anonymous=1,
			stopped_at="2099-01-01 09:00:00",
			options=[{"title": "Yes"}, {"title": "No"}],
		).insert(ignore_permissions=True)

		self.assertEqual(get_datetime(poll.stopped_at), get_datetime("2099-01-01 09:00:00"))

	def test_a_named_poll_gets_no_end_time_by_default(self):
		self.assertIsNone(self.poll().stopped_at)

	def test_the_end_time_of_an_anonymous_poll_can_move_but_not_go(self):
		poll = self.poll(anonymous=1)
		with self.as_user(self.member):
			poll.schedule_end("2099-01-01 09:00:00")
			with self.assertRaisesRegex(frappe.ValidationError, "must keep an end time"):
				poll.unschedule_end()
		poll.reload()
		self.assertEqual(get_datetime(poll.stopped_at), get_datetime("2099-01-01 09:00:00"))

	def test_a_plain_save_cannot_clear_the_end_time_of_an_anonymous_poll(self):
		poll = self.poll(anonymous=1)
		poll.stopped_at = None
		with self.assertRaisesRegex(frappe.ValidationError, "must keep an end time"):
			poll.save(ignore_permissions=True)

	def test_an_anonymous_poll_from_before_end_times_can_stay_open(self):
		poll = self.poll(anonymous=1)
		frappe.db.set_value("GP Poll", poll.name, "stopped_at", None, update_modified=False)
		poll.reload()

		poll.title = "Ship on Monday?"
		poll.save(ignore_permissions=True)

		poll.reload()
		self.assertIsNone(poll.stopped_at)


class TestPollIntegrity(PollTestCase):
	def test_vote_methods_discard_tampered_fields(self):
		"""A vote may carry nothing but the vote.

		The v2 document-method route loads stored state, but participants can invoke these
		methods through Gameplan's interaction-level `write` permission and the vote save
		deliberately runs with `ignore_permissions`. Calling the same public methods on a
		dirty document locks the stronger invariant that only server-loaded state can
		reach the database, regardless of the whitelisted surface or in-process caller.
		"""

		def tampered(poll):
			copy = frappe.get_doc("GP Poll", poll.name)
			copy.title = "HIJACKED"
			copy.anonymous = 1
			copy.multiple_answers = 1
			copy.options[0].title = "Pwned option"
			return copy

		def assert_intact(poll):
			poll.reload()
			self.assertEqual(poll.title, "Ship on Friday?")
			self.assertEqual([option.title for option in poll.options], ["Yes", "No"])
			self.assertFalse(poll.anonymous)
			self.assertFalse(poll.multiple_answers)

		poll = self.poll()
		with self.as_user(self.second_member):
			tampered(poll).submit_vote("Yes")
		assert_intact(poll)
		# ...and the vote still lands, against the poll's real option.
		self.assertEqual(self.ballots(poll), [(self.second_member.name, "Yes")])
		self.assertEqual(self.option(poll, "Yes").votes, 1)

		with self.as_user(self.second_member):
			tampered(poll).retract_vote()
		assert_intact(poll)
		self.assertEqual(poll.votes, [])

		with self.as_user(self.member):
			tampered(poll).stop_poll()
		assert_intact(poll)
		self.assertIsNotNone(poll.stopped_at)

		# Clearing `stopped_at` in the payload does not reopen the poll.
		with self.as_user(self.second_member):
			reopened = frappe.get_doc("GP Poll", poll.name)
			reopened.stopped_at = None
			with self.assertRaises(frappe.ValidationError):
				reopened.submit_vote("Yes")
		poll.reload()
		self.assertIsNotNone(poll.stopped_at)
		self.assertEqual(poll.total_votes, 0)

	def test_only_the_author_and_moderators_can_save_a_poll(self):
		"""A poll's ballot and lifecycle belong to its author, not to the space.

		`stop_poll` says so, but the whitelisted method is not the only way in: content
		inside a space is editable by every member who can reach it, so a plain
		`PUT /api/v2/document/GP Poll/<name>` lands on `save()` and never passes through
		`stop_poll`. This drives that same `save()`, loading the poll inside the other
		member's session — the builder leaves `ignore_permissions` on the doc it returns,
		so reusing that object would skip the check under test.
		"""
		poll = self.vote(self.poll(), self.member, "Yes")

		def stop(doc):
			doc.stopped_at = frappe.utils.now()

		def clear_votes(doc):
			doc.votes = []

		def rename_option(doc):
			doc.options[0].title = "Pwned option"

		def inflate(doc):
			doc.total_votes = 99

		for change in (stop, clear_votes, rename_option, inflate):
			with self.subTest(change.__name__), self.as_user(self.second_member):
				doc = frappe.get_doc("GP Poll", poll.name)
				change(doc)
				with self.assertRaises(frappe.PermissionError):
					doc.save()
		poll.reload()
		self.assertIsNone(poll.stopped_at)
		self.assertEqual(self.ballots(poll), [(self.member.name, "Yes")])
		self.assertEqual([option.title for option in poll.options], ["Yes", "No"])
		self.assertEqual(poll.total_votes, 1)

		# Voting writes the very fields the guard protects, which is why it runs through
		# submit_vote and its own participation gate rather than the `write` permission.
		# Reacting is participation too.
		self.vote(poll, self.second_member, "No")
		self.assertIn((self.second_member.name, "No"), self.ballots(poll))
		with self.as_user(self.second_member):
			frappe.get_doc("GP Poll", poll.name).react(operations=[{"emoji": THUMBS_UP, "operation": "add"}])
		poll.reload()
		self.assertEqual(
			[(row.user, row.emoji) for row in poll.get_reactions()], [(self.second_member.name, THUMBS_UP)]
		)

		# The owner, and a community admin moderating, may still save the poll.
		with self.as_user(self.member):
			owned = frappe.get_doc("GP Poll", poll.name)
			stop(owned)
			owned.save()
		self.assertIsNotNone(frappe.db.get_value("GP Poll", poll.name, "stopped_at"))

		moderated_poll = self.poll()
		self.make_community_admin(self.second_member)
		with self.as_user(self.second_member):
			moderated = frappe.get_doc("GP Poll", moderated_poll.name)
			stop(moderated)
			moderated.save()
		self.assertIsNotNone(frappe.db.get_value("GP Poll", moderated_poll.name, "stopped_at"))

	def test_who_may_read_vote_on_and_delete_a_poll(self):
		poll = self.poll()
		self.assert_allowed(poll, "read", self.second_member)
		self.assertEqual(self.vote(poll, self.second_member, "Yes").total_votes, 1)

		self.assert_allowed(poll, "delete", self.member)  # its owner
		self.assert_allowed(poll, "delete", self.admin)  # global admin
		self.assert_not_allowed(poll, "delete", self.second_member)
		self.assert_not_allowed(poll, "delete", self.outsider)

		# A poll nobody outside the space can reach: only `member` is in this space.
		private_space = create_space(
			"Locked Space", self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		private_discussion = create_discussion("Locked thread", private_space, owner=self.member)
		private_poll = create_poll("Ship on Friday?", private_discussion, owner=self.member)

		self.assert_not_allowed(private_poll, "read", self.second_member)
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Poll", private_poll.name).submit_vote("Yes")
		self.assertEqual(frappe.db.get_value("GP Poll", private_poll.name, "total_votes"), 0)

		filters = {"discussion": private_discussion.name}
		with self.as_user(self.member):
			visible = frappe.get_list("GP Poll", filters=filters, pluck="name")
		self.assertEqual([str(name) for name in visible], [str(private_poll.name)])
		with self.as_user(self.second_member):
			self.assertEqual(frappe.get_list("GP Poll", filters=filters, pluck="name"), [])

		# A stopped poll does not leak its state outside the space.
		self.stop(private_poll, self.member)
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError) as refused:
			frappe.get_doc("GP Poll", private_poll.name).submit_vote("Yes")
		self.assertNotIn("Poll has ended", str(refused.exception))

	def test_posting_and_deleting_a_poll_moves_the_threads_counters(self):
		"""Posting a poll is posting in the thread, so the thread's counters have to move.

		The feed sorts and attributes a thread by `last_post_at` / `last_post_by` and shows
		`comments_count` and `participants_count` on the row, so a poll that left them
		alone would make an active thread look untouched since its last comment. Deleting
		the poll has to walk all of that back — `GPPoll.after_delete` refreshes them.
		"""
		fields = ["comments_count", "participants_count", "last_post_type", "last_post", "last_post_by"]
		fields.append("last_post_at")

		def meta():
			return frappe.db.get_value("GP Discussion", self.discussion.name, fields, as_dict=True)

		self.assertEqual(meta().comments_count, 0)
		with self.as_user(self.second_member):
			poll = create_poll("Ship on Friday?", self.discussion)

		posted = meta()
		self.assertEqual(posted.comments_count, 1)
		# The thread's owner plus the poll's author — a poll's author is a participant in
		# the thread just as a commenter is.
		self.assertEqual(posted.participants_count, 2)
		self.assertEqual(posted.last_post_type, "GP Poll")
		self.assertEqual(str(posted.last_post), str(poll.name))
		self.assertEqual(posted.last_post_by, self.second_member.name)
		self.assertEqual(posted.last_post_at, get_datetime(poll.creation))

		with self.as_user(self.second_member):
			frappe.delete_doc("GP Poll", poll.name)

		deleted = meta()
		self.assertEqual(deleted.comments_count, 0)
		self.assertEqual(deleted.participants_count, 1)
		self.assertIsNone(deleted.last_post_type)
		self.assertFalse(deleted.last_post)
		self.assertEqual(deleted.last_post_by, self.member.name)
		# Nothing left in the thread, so the discussion is its own last post again.
		self.assertEqual(deleted.last_post_at, get_datetime(self.discussion.creation))

	def test_deleting_a_discussion_takes_other_members_polls(self):
		"""Deleting a discussion takes the polls inside it, whoever posted them.

		The delete cascade in `gameplan/mixins/on_delete.py` removes each child on behalf
		of a parent whose own delete was already authorised, so the per-poll owner rule
		must not be re-applied to it — otherwise one other member's poll vetoes the thread
		owner's delete and rolls the whole operation back.
		"""
		poll = create_poll("Second member's poll", self.discussion, owner=self.second_member)

		# The exemption does not reach a direct delete: `member` owns the discussion but
		# not the poll, and is no kind of admin.
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("GP Poll", poll.name)
		self.assertTrue(frappe.db.exists("GP Poll", poll.name))

		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", self.discussion.name)
		self.assertFalse(frappe.db.exists("GP Poll", poll.name))
		self.assertFalse(frappe.db.exists("GP Discussion", self.discussion.name))


class TestPollInComment(PollTestCase):
	"""A poll written into a comment as a `data-poll-draft` block."""

	def comment(self, content, user=None):
		with self.as_user(user or self.member):
			return frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Discussion",
				reference_name=self.discussion.name,
				content=content,
			).insert()

	def edit(self, comment, content, user=None):
		with self.as_user(user or self.member):
			comment = frappe.get_doc("GP Comment", comment.name)
			comment.content = content
			comment.save()
		return comment

	def content_of(self, comment):
		return frappe.db.get_value("GP Comment", comment.name, "content")

	def poll_of(self, comment):
		return frappe.db.get_value("GP Poll", {"comment": comment.name})

	def test_a_poll_block_creates_a_poll_people_can_vote_on(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}<p>After</p>")

		poll = frappe.get_doc("GP Poll", self.poll_of(comment))
		self.assertEqual(poll.discussion, str(self.discussion.name))
		self.assertEqual(poll.owner, self.member.name)
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])

		# The block is stamped with the poll and the text around it is kept.
		saved = self.content_of(comment)
		self.assertEqual(saved, f"<p>Before</p>{stamped_block(poll.name)}<p>After</p>")
		self.assertNotIn("data-poll-draft", saved)

		# The attached poll is not counted as its own post.
		self.discussion.reload()
		self.assertEqual(self.discussion.comments_count, 1)
		self.assertEqual(self.discussion.last_post_type, "GP Comment")
		self.assertEqual(str(self.discussion.last_post), str(comment.name))

		self.assertEqual(self.option(self.vote(poll, self.second_member, "Pizza"), "Pizza").votes, 1)

		# A comment can be just a poll, and empty options are left out.
		only_a_poll = self.comment(poll_block(options=("Pizza", "Salad", "")))
		poll = frappe.get_doc("GP Poll", self.poll_of(only_a_poll))
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])

	def test_invalid_poll_blocks_are_rejected(self):
		with self.subTest("two polls"), self.assertRaises(frappe.ValidationError):
			self.comment(poll_block() + poll_block("Dinner?"))
		with self.subTest("no options"), self.assertRaises(frappe.ValidationError):
			self.comment(poll_block(options=()))
		for draft in ([], {"title": "Lunch?", "options": ["Pizza", "Salad"]}, {"title": "Lunch?"}):
			block = f'<div data-type="poll" data-poll-draft="{html.escape(json.dumps(draft))}"></div>'
			with self.subTest(draft=draft), self.assertRaises(frappe.ValidationError) as raised:
				self.comment(block)
			self.assertIn("Invalid poll", str(raised.exception))

		# A poll-only comment still checks the other mandatory fields...
		field = frappe.get_meta("GP Comment").get_field("deleted_at")
		with patch.object(field, "reqd", 1), self.assertRaises(frappe.MandatoryError) as raised:
			self.comment(poll_block())
		self.assertIn("deleted_at", str(raised.exception))
		self.assertNotIn("content", str(raised.exception))

		# ...and a comment with neither text nor a poll of its own is still rejected.
		other = self.poll()
		for content in ("<p></p>", stamped_block(other.name)):
			with self.subTest(content=content), self.assertRaises(frappe.MandatoryError):
				self.comment(content)

		# A block pointing at another poll is dropped, and that poll is left alone.
		copied = self.comment(f"<p>Copied</p>{stamped_block(other.name)}")
		self.assertEqual(self.content_of(copied), "<p>Copied</p>")
		self.assertTrue(frappe.db.exists("GP Poll", other.name))
		self.assertFalse(self.poll_of(copied))

	def test_editing_a_comment_with_a_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(comment)

		self.edit(comment, self.content_of(comment) + "<p>Later</p>")
		self.assertEqual(self.poll_of(comment), poll)

		# Another member can edit the text around the poll.
		self.edit(comment, self.content_of(comment) + "<p>Even later</p>", user=self.second_member)
		self.assertEqual(self.poll_of(comment), poll)
		self.assertIn("<p>Even later</p>", self.content_of(comment))

		# Editing a comment down to its own poll is allowed.
		with self.as_user(self.member):
			set_value("GP Comment", comment.name, "content", stamped_block(poll))
		self.assertEqual(str(self.poll_of(comment)), str(poll))

		# Removing the block deletes the poll.
		self.edit(comment, "<p>Before</p>")
		self.assertFalse(frappe.db.exists("GP Poll", poll))

		# So does deleting the comment.
		deleted = self.comment(poll_block())
		poll = self.poll_of(deleted)
		with self.as_user(self.member):
			frappe.delete_doc("GP Comment", deleted.name)
		self.assertFalse(frappe.db.exists("GP Poll", poll))

		# Another member cannot remove the poll.
		guarded = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(guarded)
		with self.assertRaises(frappe.PermissionError) as raised:
			self.edit(guarded, "<p>Before</p>", user=self.second_member)
		self.assertIn("Only the poll's owner can remove it", str(raised.exception))
		self.assertTrue(frappe.db.exists("GP Poll", poll))

	def test_a_poll_stays_with_its_comment(self):
		comment = self.comment(poll_block())
		poll = self.poll_of(comment)
		standalone = self.poll()
		other_comment = create_comment(self.discussion, owner=self.member)
		other_discussion = create_discussion("Other thread", self.space, owner=self.member)

		def stored(doctype, name, field):
			return str(frappe.db.get_value(doctype, name, field))

		for label, doctype, name, field, value in (
			("poll to another comment", "GP Poll", poll, "comment", other_comment.name),
			("standalone poll into a comment", "GP Poll", standalone.name, "comment", other_comment.name),
			("poll to another discussion", "GP Poll", poll, "discussion", other_discussion.name),
		):
			before = stored(doctype, name, field)
			with self.subTest(label), self.as_user(self.member):
				with self.assertRaises(frappe.ValidationError):
					set_value(doctype, name, field, value)
			self.assertEqual(stored(doctype, name, field), before)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError) as raised:
			set_value("GP Comment", comment.name, "reference_name", other_discussion.name)
		self.assertIn("A comment with a poll cannot be moved", str(raised.exception))
		self.assertEqual(stored("GP Comment", comment.name, "reference_name"), str(self.discussion.name))
		self.assertEqual(stored("GP Poll", poll, "discussion"), str(self.discussion.name))

		# A comment without a poll can still be moved.
		with self.as_user(self.member):
			set_value("GP Comment", other_comment.name, "reference_name", other_discussion.name)
		self.assertEqual(
			stored("GP Comment", other_comment.name, "reference_name"), str(other_discussion.name)
		)

		# A poll cannot be attached to someone else's comment, or to one in another thread.
		someone_elses = create_comment(self.discussion, owner=self.second_member)
		for comment, error in (
			(someone_elses, frappe.PermissionError),
			(other_comment, frappe.ValidationError),
		):
			with self.subTest(comment=comment.name), self.as_user(self.member):
				with self.assertRaises(error):
					frappe.get_doc(
						doctype="GP Poll",
						title="Hijack?",
						discussion=self.discussion.name,
						comment=comment.name,
						options=[{"title": "Yes"}, {"title": "No"}],
					).insert()


class TestPollInOpeningPost(PollTestCase):
	"""A poll written into a discussion's opening post, the same way as one in a comment."""

	def post(self, content, user=None):
		with self.as_user(user or self.member):
			return frappe.get_doc(
				doctype="GP Discussion", title="Lunch plans", project=self.space.name, content=content
			).insert()

	def edit(self, discussion, content, user=None):
		with self.as_user(user or self.member):
			discussion = frappe.get_doc("GP Discussion", discussion.name)
			discussion.content = content
			discussion.save()
		return discussion

	def poll_of(self, discussion):
		return frappe.db.get_value("GP Poll", {"discussion": discussion.name, "opening_post": 1})

	def test_a_poll_block_creates_a_poll_that_is_not_a_post(self):
		discussion = self.post(f"<p>Before</p>{poll_block()}<p>After</p>")

		poll = frappe.get_doc("GP Poll", self.poll_of(discussion))
		self.assertEqual((poll.owner, poll.comment), (self.member.name, None))
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])
		saved = frappe.db.get_value("GP Discussion", discussion.name, "content")
		self.assertEqual(saved, f"<p>Before</p>{stamped_block(poll.name)}<p>After</p>")

		discussion.reload()
		self.assertEqual(discussion.comments_count, 0)
		self.assertFalse(discussion.last_post_type)
		with self.as_user(self.second_member):
			self.assertIsNone(frappe.get_doc("GP Discussion", discussion.name).as_dict().last_unread_poll)

		self.assertEqual(self.option(self.vote(poll, self.second_member, "Salad"), "Salad").votes, 1)

		with self.assertRaises(frappe.ValidationError) as raised:
			self.post(poll_block() + poll_block(title="Dinner?"))
		self.assertIn("only have one poll", str(raised.exception))

		# The block sets the end time, which must be a future site-time timestamp.
		timed = self.post(poll_block(stopped_at="2099-01-01 09:00:00"))
		ends_at = frappe.db.get_value("GP Poll", self.poll_of(timed), "stopped_at")
		self.assertEqual(get_datetime(ends_at), get_datetime("2099-01-01 09:00:00"))
		for value in ("2020-01-01 09:00:00", "2099-01-01T09:00:00+05:30", "tomorrow", 5):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				self.post(poll_block(stopped_at=value))

	def test_editing_an_opening_post_with_a_poll(self):
		# Only the author can add a poll when editing.
		someone_elses = self.post("<p>Hi</p>")
		with self.assertRaises(frappe.PermissionError):
			self.edit(someone_elses, f"<p>Hi</p>{poll_block()}", user=self.second_member)

		# The author can add one, and editing the text keeps it.
		discussion = self.post("<p>Hi</p>")
		self.edit(discussion, f"<p>Hi</p>{poll_block()}")
		poll = self.poll_of(discussion)
		self.assertTrue(poll)
		self.edit(discussion, f"<p>Hello</p>{stamped_block(poll)}")
		self.assertEqual(self.poll_of(discussion), poll)

		# Another member can edit the text around the poll.
		self.edit(discussion, f"<p>Fixed a typo</p>{stamped_block(poll)}", user=self.second_member)
		self.assertEqual(self.poll_of(discussion), poll)

		# Removing the block deletes the poll.
		self.edit(discussion, "<p>Hi</p>")
		self.assertFalse(frappe.db.exists("GP Poll", poll))

		# Another member cannot remove it.
		guarded = self.post(f"<p>Hi</p>{poll_block()}")
		poll = self.poll_of(guarded)
		with self.assertRaises(frappe.PermissionError) as raised:
			self.edit(guarded, "<p>Hi</p>", user=self.second_member)
		self.assertIn("Only the poll's owner can remove it", str(raised.exception))
		self.assertTrue(frappe.db.exists("GP Poll", poll))

	def test_the_poll_stays_in_its_opening_post(self):
		discussion = self.post(poll_block())
		poll = self.poll_of(discussion)

		for field, value in (("discussion", self.discussion.name), ("opening_post", 0)):
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
				with self.as_user(self.member):
					doc = frappe.get_doc("GP Poll", poll)
					doc.set(field, value)
					doc.save()

		other = create_space("Other Poll Space", self.community)
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", discussion.name).move_to_project(other.name)
		self.assertEqual(self.poll_of(discussion), poll)

		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", discussion.name)
		self.assertFalse(frappe.db.exists("GP Poll", poll))

	def test_a_scheduled_post_and_its_poll(self):
		from gameplan.gameplan.doctype.gp_draft.gp_draft import publish_due_drafts

		def draft(content):
			with self.as_user(self.member):
				return frappe.get_doc(
					doctype="GP Draft",
					type="Discussion",
					title="Lunch plans",
					project=self.space.name,
					content=content,
				).insert()

		# A post cannot be scheduled after its poll ends.
		timed = draft(poll_block(stopped_at="2099-01-01 09:00:00"))
		with self.as_user(self.member):
			with self.assertRaises(frappe.ValidationError):
				timed.schedule("2099-01-01 09:00:00")
			timed.schedule("2099-01-01 08:00:00")
		self.assertTrue(timed.scheduled_at)

		# A due post gets its poll when it publishes.
		due = draft(poll_block())
		frappe.db.set_value("GP Draft", due.name, "scheduled_at", add_days(now_datetime(), -1))
		with patch("frappe.db.commit"):
			publish_due_drafts()
		poll = frappe.get_doc("GP Poll", {"opening_post": 1, "title": "Lunch?"})
		self.assertEqual(poll.owner, self.member.name)
