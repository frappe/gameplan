# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Polls: casting and retracting votes, stopping a poll, and who may do either.

A poll is content that lives inside a discussion, so it takes that discussion's space
for access: everyone who can reach the space may vote, and nobody else can even see it.
Voting itself is participation (like reacting), which is why the vote methods are the
gate rather than the `write` permission — see GPPoll.save_after_voting. That save skips
permissions, so the methods first rebuild all poll state from storage
(`with_stored_document`); TestTamperedVotePayload locks that invariant.

The other half of that rule is that a poll's ballot and lifecycle belong to its author:
`write` alone must not let another member stop a poll or rewrite its votes, whether they
go through `stop_poll` or straight at the document — TestPollFieldProtection locks that.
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
from frappe.utils import add_days, get_datetime, now_datetime

from gameplan.gameplan.doctype.gp_poll.gp_poll import GPPoll
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	declared_http_methods,
	grant_guest_access,
)

# A fixed instant to stop a poll at. Far enough ahead that the real clock never reaches
# it, so a test that forgets to freeze the clock fails instead of passing by accident.
STOP_INSTANT = get_datetime("2099-01-01 09:00:00.500000")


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


class TestPollVoting(PollTestCase):
	def test_vote_is_recorded_against_the_voter_and_updates_the_tally(self):
		poll = self.poll()

		self.vote(poll, self.second_member, "Yes")

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.second_member.name, "Yes")])
		self.assertEqual(self.option(poll, "Yes").votes, 1)
		self.assertEqual(self.option(poll, "Yes").percentage, 100)
		self.assertEqual(self.option(poll, "No").votes, 0)
		self.assertEqual(self.option(poll, "No").percentage, 0)

	def test_tally_splits_across_voters(self):
		poll = self.poll()

		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "No")

		self.assertEqual(poll.total_votes, 2)
		self.assertEqual(self.option(poll, "Yes").percentage, 50)
		self.assertEqual(self.option(poll, "No").percentage, 50)

	def test_voting_again_replaces_the_previous_answer(self):
		"""A voter may change their mind: one answer per voter, and it is the latest one."""
		poll = self.poll()
		self.vote(poll, self.member, "Yes")

		self.vote(poll, self.member, "No")

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "No")])
		self.assertEqual(self.option(poll, "Yes").votes, 0)
		self.assertEqual(self.option(poll, "Yes").percentage, 0)
		self.assertEqual(self.option(poll, "No").votes, 1)
		self.assertEqual(self.option(poll, "No").percentage, 100)

	def test_repeating_the_same_answer_changes_nothing(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")

		self.vote(poll, self.member, "Yes")

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "Yes")])

	def test_changing_a_vote_leaves_the_other_voters_alone(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "Yes")

		self.vote(poll, self.member, "No")

		self.assertEqual(poll.total_votes, 2)
		self.assertEqual(
			sorted((v.user, v.option) for v in poll.votes),
			sorted([(self.member.name, "No"), (self.second_member.name, "Yes")]),
		)
		self.assertEqual(self.option(poll, "Yes").votes, 1)
		self.assertEqual(self.option(poll, "No").votes, 1)
		self.assertEqual(self.option(poll, "Yes").percentage, 50)
		self.assertEqual(self.option(poll, "No").percentage, 50)

	def test_vote_for_an_option_that_does_not_exist_is_rejected(self):
		poll = self.poll()

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.submit_vote("Maybe")

		poll.reload()
		self.assertEqual(poll.total_votes, 0)
		self.assertEqual(poll.votes, [])

	def test_duplicate_options_are_rejected_at_insert(self):
		with self.assertRaises(frappe.ValidationError):
			create_poll("Dupes", self.discussion, options=("Yes", "Yes"))

	def test_retract_vote_removes_only_the_callers_vote(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.second_member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "Yes")])
		self.assertEqual(self.option(poll, "Yes").percentage, 100)
		self.assertEqual(self.option(poll, "No").votes, 0)

	def test_retracting_the_last_vote_clears_the_tally(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.total_votes, 0)
		self.assertEqual(poll.votes, [])
		self.assertEqual(self.option(poll, "Yes").votes, 0)
		self.assertEqual(self.option(poll, "Yes").percentage, 0)

	def test_retract_without_a_vote_is_a_no_op(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.second_member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.total_votes, 1)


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

		with self.as_user(self.second_member):
			votes = poll.as_dict()["votes"]
		self.assertEqual([(v.user, v.option) for v in votes], [(self.second_member.name, "No")])
		self.assertEqual((votes[0].doctype, votes[0].parent), ("GP Poll Vote", str(poll.name)))
		self.assertTrue(votes[0].name)
		self.assertNotIn("voter_tag", votes[0])

		with self.as_user(self.admin):
			self.assertEqual(frappe.get_doc("GP Poll", poll.name).as_dict()["votes"], [])

	def test_reading_the_poll_through_the_api_keeps_your_own_vote(self):
		poll = self.poll(anonymous=1)
		self.vote(poll, self.second_member, "No")

		with self.as_user(self.second_member):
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


class TestMultipleAnswerPoll(PollTestCase):
	"""`multiple_answers` lifts the one-vote guard to one vote per user *per option*.

	A percentage answers "how many of the people who voted picked this?", so it is a
	share of the voters, not of the answer rows. On a multiple-answer poll the shares can
	therefore add up to more than 100% — the standard for "select all that apply" — and
	they read against the UI's own label, "N answers from M people".
	"""

	def test_a_voter_can_pick_several_options(self):
		poll = self.poll(multiple_answers=1, options=("Yes", "No", "Later"))

		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "Later")

		self.assertEqual(poll.total_votes, 2)
		self.assertEqual(sorted(v.option for v in poll.votes if v.user == self.member.name), ["Later", "Yes"])
		self.assertEqual(self.option(poll, "Yes").votes, 1)
		self.assertEqual(self.option(poll, "Later").votes, 1)
		self.assertEqual(self.option(poll, "No").votes, 0)
		# The only voter picked both, so both are at 100% of the people who voted.
		self.assertEqual(self.option(poll, "Yes").percentage, 100)
		self.assertEqual(self.option(poll, "Later").percentage, 100)

	def test_percentages_are_a_share_of_the_voters_not_of_the_answers(self):
		poll = self.poll(multiple_answers=1, options=("Yes", "No", "Later"))

		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "Later")
		self.vote(poll, self.second_member, "Yes")

		# Three answers from two people: everyone picked "Yes", half also picked "Later".
		self.assertEqual(poll.total_votes, 3)
		self.assertEqual(self.option(poll, "Yes").percentage, 100)
		self.assertEqual(self.option(poll, "Later").percentage, 50)
		self.assertEqual(self.option(poll, "No").percentage, 0)

	def test_repeat_vote_for_the_same_option_is_ignored(self):
		poll = self.poll(multiple_answers=1)

		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "Yes")

		self.assertEqual(poll.total_votes, 1)
		self.assertEqual(self.option(poll, "Yes").votes, 1)

	def test_a_single_answer_can_be_retracted(self):
		poll = self.poll(multiple_answers=1)
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "No")

		with self.as_user(self.member):
			poll.retract_vote(option="Yes")
		poll.reload()

		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "No")])
		self.assertEqual(self.option(poll, "Yes").votes, 0)
		self.assertEqual(self.option(poll, "No").percentage, 100)

	def test_retract_without_an_option_drops_every_answer(self):
		poll = self.poll(multiple_answers=1)
		self.vote(poll, self.member, "Yes")
		self.vote(poll, self.member, "No")

		with self.as_user(self.member):
			poll.retract_vote()
		poll.reload()

		self.assertEqual(poll.votes, [])
		self.assertEqual(poll.total_votes, 0)

	def test_anonymous_multiple_answer_poll_is_rejected(self):
		with self.assertRaisesRegex(
			frappe.ValidationError,
			"Anonymous polls cannot allow multiple answers",
		):
			self.poll(anonymous=1, multiple_answers=1)


class TestStoppingAPoll(PollTestCase):
	def test_owner_can_stop_the_poll(self):
		poll = self.poll()

		with self.as_user(self.member):
			poll.stop_poll()
		poll.reload()

		self.assertIsNotNone(poll.stopped_at)

	def test_global_admin_can_stop_another_members_poll(self):
		poll = self.poll()

		with self.as_user(self.admin):
			poll.stop_poll()
		poll.reload()

		self.assertIsNotNone(poll.stopped_at)

	def test_community_admin_can_stop_another_members_poll(self):
		poll = self.poll()
		community = frappe.get_doc("GP Team", self.community.name)
		community.get_member(self.second_member.name).is_admin = 1
		community.save(ignore_permissions=True)

		with self.as_user(self.second_member):
			poll.stop_poll()
		poll.reload()

		self.assertIsNotNone(poll.stopped_at)

	def test_another_member_cannot_stop_the_poll(self):
		poll = self.poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			poll.stop_poll()

		poll.reload()
		self.assertIsNone(poll.stopped_at)

	def test_outsider_cannot_stop_the_poll(self):
		poll = self.poll()

		with self.as_user(self.outsider), self.assertRaises(frappe.PermissionError):
			poll.stop_poll()

	def test_voting_on_a_stopped_poll_is_rejected(self):
		poll = self.poll()
		with self.as_user(self.member):
			poll.stop_poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.ValidationError):
			poll.submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.total_votes, 0)

	def test_retracting_on_a_stopped_poll_is_rejected(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")
		with self.as_user(self.member):
			poll.stop_poll()

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.retract_vote()

		poll.reload()
		self.assertEqual(poll.total_votes, 1)

	def test_a_poll_set_to_end_later_still_accepts_votes(self):
		poll = self.poll()
		frappe.db.set_value("GP Poll", poll.name, "stopped_at", add_days(now_datetime(), 1))
		poll.reload()

		self.vote(poll, self.second_member, "Yes")

		self.assertEqual(poll.total_votes, 1)


class TestSchedulingTheEnd(PollTestCase):
	"""The author can give an open poll an end time, move it, or take it away."""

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

	def test_a_past_end_time_is_refused(self):
		poll = self.poll()
		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			poll.schedule_end(add_days(now_datetime(), -1))
		poll.reload()
		self.assertIsNone(poll.stopped_at)

	def test_an_ended_poll_cannot_be_reopened(self):
		poll = self.poll()
		with self.as_user(self.member):
			poll.stop_poll()
			with self.assertRaises(frappe.ValidationError):
				poll.schedule_end("2099-01-01 09:00:00")
			with self.assertRaises(frappe.ValidationError):
				poll.unschedule_end()
		poll.reload()
		self.assertIsNotNone(poll.stopped_at)

	def test_another_member_cannot_change_the_end_time(self):
		poll = self.poll()
		refused = r"Only the owner or an admin can change the end time of the poll"
		with self.as_user(self.second_member):
			with self.assertRaisesRegex(frappe.PermissionError, refused):
				poll.schedule_end("2099-01-01 09:00:00")
			with self.assertRaisesRegex(frappe.PermissionError, refused):
				poll.unschedule_end()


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


class TestTheStopInstant(PollTestCase):
	"""`stopped_at` names the moment the poll stops, not the last moment it runs.

	`stop_poll` stamps it with the current time, so if that exact microsecond still
	counted as open a vote could land after the stop was recorded. The boundary is
	therefore inclusive, and the discussion feed reads the same rule — see
	TestFeedOngoingPolls.test_the_feed_and_the_ballot_close_at_the_same_instant.
	"""

	def stopping_poll(self):
		poll = self.poll()
		frappe.db.set_value("GP Poll", poll.name, "stopped_at", STOP_INSTANT, update_modified=False)
		poll.reload()
		return poll

	def test_a_vote_at_the_stop_instant_is_refused(self):
		poll = self.stopping_poll()

		with frozen_clock(STOP_INSTANT), self.as_user(self.second_member):
			with self.assertRaises(frappe.ValidationError):
				poll.submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.total_votes, 0)

	def test_a_vote_a_microsecond_earlier_is_accepted(self):
		"""The other side of the same boundary: closing it one tick early would end
		every poll before the instant it advertises."""
		poll = self.stopping_poll()

		with frozen_clock(STOP_INSTANT - timedelta(microseconds=1)), self.as_user(self.second_member):
			poll.submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.total_votes, 1)

	def test_a_retraction_at_the_stop_instant_is_refused(self):
		poll = self.stopping_poll()
		self.vote(poll, self.second_member, "Yes")

		with frozen_clock(STOP_INSTANT), self.as_user(self.second_member):
			with self.assertRaises(frappe.ValidationError):
				poll.retract_vote()

		poll.reload()
		self.assertEqual(poll.total_votes, 1)


class TestArchivedPoll(PollTestCase):
	def setUp(self):
		super().setUp()
		self.poll_doc = self.poll()

	def archive_space(self):
		self.space.reload()
		self.space.archive()

	def test_poll_in_an_archived_space_remains_readable(self):
		self.archive_space()

		with self.as_user(self.second_member):
			poll = frappe.get_doc("GP Poll", self.poll_doc.name)
			# frappe.get_doc runs no permission check of its own, so ask for one.
			poll.check_permission("read")

		self.assertEqual(poll.title, "Ship on Friday?")

	def test_cannot_vote_in_an_archived_space(self):
		self.archive_space()

		with (
			self.as_user(self.second_member),
			self.assertRaisesRegex(
				frappe.ValidationError,
				r"Space Poll Space is archived\. Cannot vote in polls\.",
			),
		):
			self.poll_doc.submit_vote("Yes")

		self.poll_doc.reload()
		self.assertEqual(self.poll_doc.total_votes, 0)

	def test_cannot_retract_a_vote_in_an_archived_space(self):
		self.vote(self.poll_doc, self.second_member, "Yes")
		self.archive_space()

		with (
			self.as_user(self.second_member),
			self.assertRaisesRegex(
				frappe.ValidationError,
				r"Space Poll Space is archived\. Cannot retract votes from polls\.",
			),
		):
			self.poll_doc.retract_vote()

		self.poll_doc.reload()
		self.assertEqual(
			[(vote.user, vote.option) for vote in self.poll_doc.votes],
			[(self.second_member.name, "Yes")],
		)

	def test_cannot_stop_a_poll_in_an_archived_space(self):
		self.archive_space()

		with (
			self.as_user(self.member),
			self.assertRaisesRegex(
				frappe.ValidationError,
				r"Space Poll Space is archived\. Cannot stop polls\.",
			),
		):
			self.poll_doc.stop_poll()

		self.poll_doc.reload()
		self.assertIsNone(self.poll_doc.stopped_at)


class TestTamperedVotePayload(PollTestCase):
	"""A vote may carry nothing but the vote.

	The v2 document-method route loads stored state, but participants can invoke these
	methods through Gameplan's interaction-level `write` permission and the vote save
	deliberately runs with `ignore_permissions`. These tests call the same public methods
	on a dirty document to lock the stronger invariant that only server-loaded state can
	reach the database, regardless of the whitelisted surface or in-process caller.
	"""

	def tampered(self, poll):
		copy = frappe.get_doc("GP Poll", poll.name)
		copy.title = "HIJACKED"
		copy.anonymous = 1
		copy.multiple_answers = 1
		copy.options[0].title = "Pwned option"
		return copy

	def assert_poll_intact(self, poll):
		poll.reload()
		self.assertEqual(poll.title, "Ship on Friday?")
		self.assertEqual([option.title for option in poll.options], ["Yes", "No"])
		self.assertFalse(poll.anonymous)
		self.assertFalse(poll.multiple_answers)

	def test_submit_vote_discards_the_fields_the_caller_sent(self):
		poll = self.poll()

		with self.as_user(self.second_member):
			self.tampered(poll).submit_vote("Yes")

		self.assert_poll_intact(poll)
		# ...and the vote still lands, against the poll's real option
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.second_member.name, "Yes")])
		self.assertEqual(self.option(poll, "Yes").votes, 1)

	def test_retract_vote_discards_the_fields_the_caller_sent(self):
		poll = self.poll()
		self.vote(poll, self.second_member, "Yes")

		with self.as_user(self.second_member):
			self.tampered(poll).retract_vote()

		self.assert_poll_intact(poll)
		self.assertEqual(poll.votes, [])

	def test_stop_poll_discards_the_fields_the_caller_sent(self):
		poll = self.poll()

		with self.as_user(self.member):
			self.tampered(poll).stop_poll()

		self.assert_poll_intact(poll)
		self.assertIsNotNone(poll.stopped_at)

	def test_clearing_stopped_at_in_the_payload_does_not_reopen_the_poll(self):
		poll = self.poll()
		with self.as_user(self.member):
			poll.stop_poll()

		with self.as_user(self.second_member):
			reopened = frappe.get_doc("GP Poll", poll.name)
			reopened.stopped_at = None
			with self.assertRaises(frappe.ValidationError):
				reopened.submit_vote("Yes")

		poll.reload()
		self.assertIsNotNone(poll.stopped_at)
		self.assertEqual(poll.total_votes, 0)


class TestPollFieldProtection(PollTestCase):
	"""A poll's ballot and lifecycle belong to its author, not to the space.

	`stop_poll` says so, but the whitelisted method is not the only way in: content
	inside a space is editable by every member who can reach it, so a plain
	`PUT /api/v2/document/GP Poll/<name>` lands on `save()` and never passes through
	`stop_poll`. These tests drive that same `save()`, loading the poll inside the other
	member's session — the builder leaves `ignore_permissions` on the doc it returns, so
	reusing that object would skip the check under test.
	"""

	def test_another_member_cannot_stop_the_poll_by_saving_it(self):
		poll = self.poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			tampered = frappe.get_doc("GP Poll", poll.name)
			tampered.stopped_at = frappe.utils.now()
			tampered.save()

		poll.reload()
		self.assertIsNone(poll.stopped_at)

	def test_another_member_cannot_rewrite_the_recorded_votes(self):
		poll = self.poll()
		self.vote(poll, self.member, "Yes")

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			tampered = frappe.get_doc("GP Poll", poll.name)
			tampered.votes = []
			tampered.save()

		poll.reload()
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.member.name, "Yes")])

	def test_another_member_cannot_rewrite_the_options(self):
		poll = self.poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			tampered = frappe.get_doc("GP Poll", poll.name)
			tampered.options[0].title = "Pwned option"
			tampered.save()

		poll.reload()
		self.assertEqual([option.title for option in poll.options], ["Yes", "No"])

	def test_another_member_cannot_inflate_the_vote_count(self):
		poll = self.poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			tampered = frappe.get_doc("GP Poll", poll.name)
			tampered.total_votes = 99
			tampered.save()

		poll.reload()
		self.assertEqual(poll.total_votes, 0)

	def test_the_owner_may_still_save_the_poll(self):
		poll = self.poll()

		with self.as_user(self.member):
			owned = frappe.get_doc("GP Poll", poll.name)
			owned.stopped_at = frappe.utils.now()
			owned.save()

		poll.reload()
		self.assertIsNotNone(poll.stopped_at)

	def test_a_community_admin_may_still_moderate_the_poll(self):
		poll = self.poll()
		community = frappe.get_doc("GP Team", self.community.name)
		community.get_member(self.second_member.name).is_admin = 1
		community.save(ignore_permissions=True)

		with self.as_user(self.second_member):
			moderated = frappe.get_doc("GP Poll", poll.name)
			moderated.stopped_at = frappe.utils.now()
			moderated.save()

		poll.reload()
		self.assertIsNotNone(poll.stopped_at)

	def test_the_guard_does_not_block_voting(self):
		"""Voting writes the very fields the guard protects, which is why it runs through
		submit_vote and its own participation gate rather than the `write` permission."""
		poll = self.poll()

		self.vote(poll, self.second_member, "Yes")

		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.second_member.name, "Yes")])

	def test_the_guard_does_not_block_reacting(self):
		poll = self.poll()

		with self.as_user(self.second_member):
			frappe.get_doc("GP Poll", poll.name).react(operations=[{"emoji": "👍", "operation": "add"}])

		poll.reload()
		self.assertEqual(
			[(row.user, row.emoji) for row in poll.get_reactions()], [(self.second_member.name, "👍")]
		)


class TestPollInAClosedDiscussion(PollTestCase):
	"""A closed discussion refuses a poll, exactly as it refuses a comment.

	The composer disappears client-side once a thread is closed, so nothing in the UI ever
	exercises the server guard — which is precisely why it needs a test of its own.
	"""

	def close(self):
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", self.discussion.name).close_discussion()

	def reopen(self):
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", self.discussion.name).reopen_discussion()

	def test_a_poll_cannot_be_added_to_a_closed_discussion(self):
		self.close()

		with self.assertRaisesRegex(frappe.ValidationError, "Cannot add a poll to a closed discussion"):
			create_poll("Too late?", self.discussion)

		self.assertEqual(frappe.db.count("GP Poll", {"discussion": self.discussion.name}), 0)

	def test_the_guard_only_bites_while_the_discussion_is_closed(self):
		"""The other side of the same rule: an open thread — and a reopened one — still
		takes polls, so the guard cannot simply refuse everything."""
		poll = self.poll()
		self.close()
		self.reopen()

		reopened_poll = create_poll("Back on?", self.discussion)

		self.assertTrue(frappe.db.exists("GP Poll", poll.name))
		self.assertTrue(frappe.db.exists("GP Poll", reopened_poll.name))


class TestPollUpdatesItsDiscussion(PollTestCase):
	"""Posting a poll is posting in the thread, so the thread's counters have to move.

	The feed sorts and attributes a thread by `last_post_at` / `last_post_by` and shows
	`comments_count` and `participants_count` on the row, so a poll that left them alone
	would make an active thread look untouched since its last comment. Deleting the poll
	has to walk all of that back — `GPPoll.after_delete` refreshes the same fields.
	"""

	def meta(self):
		return frappe.db.get_value(
			"GP Discussion",
			self.discussion.name,
			["comments_count", "participants_count", "last_post_type", "last_post", "last_post_by"],
			as_dict=True,
		)

	def last_post_at(self):
		return frappe.db.get_value("GP Discussion", self.discussion.name, "last_post_at")

	def test_posting_a_poll_moves_the_threads_counters(self):
		self.assertEqual(self.meta().comments_count, 0)

		with self.as_user(self.second_member):
			poll = create_poll("Ship on Friday?", self.discussion)

		meta = self.meta()
		self.assertEqual(meta.comments_count, 1)
		# The thread's owner plus the poll's author — a poll's author is a participant in
		# the thread just as a commenter is.
		self.assertEqual(meta.participants_count, 2)
		self.assertEqual(meta.last_post_type, "GP Poll")
		self.assertEqual(str(meta.last_post), str(poll.name))
		self.assertEqual(meta.last_post_by, self.second_member.name)
		self.assertEqual(self.last_post_at(), get_datetime(poll.creation))

	def test_deleting_the_poll_moves_them_back(self):
		with self.as_user(self.second_member):
			poll = create_poll("Ship on Friday?", self.discussion)
		self.assertEqual(self.meta().comments_count, 1)

		with self.as_user(self.second_member):
			frappe.delete_doc("GP Poll", poll.name)

		meta = self.meta()
		self.assertEqual(meta.comments_count, 0)
		self.assertEqual(meta.participants_count, 1)
		self.assertIsNone(meta.last_post_type)
		self.assertFalse(meta.last_post)
		self.assertEqual(meta.last_post_by, self.member.name)
		# Nothing left in the thread, so the discussion is its own last post again.
		self.assertEqual(self.last_post_at(), get_datetime(self.discussion.creation))


class TestDeletingAPoll(PollTestCase):
	"""Deleting a discussion takes the polls inside it, whoever posted them.

	The delete cascade in `gameplan/mixins/on_delete.py` removes each child on behalf of
	a parent whose own delete was already authorised, so the per-poll owner rule must not
	be re-applied to it — otherwise one other member's poll vetoes the thread owner's
	delete and rolls the whole operation back.
	"""

	def test_discussion_owner_can_delete_a_thread_holding_another_members_poll(self):
		poll = create_poll("Second member's poll", self.discussion, owner=self.second_member)

		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", self.discussion.name)

		self.assertFalse(frappe.db.exists("GP Poll", poll.name))
		self.assertFalse(frappe.db.exists("GP Discussion", self.discussion.name))

	def test_the_cascade_exemption_does_not_reach_a_direct_delete(self):
		poll = create_poll("Second member's poll", self.discussion, owner=self.second_member)

		# `member` owns the discussion but not the poll, and is no kind of admin.
		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("GP Poll", poll.name)

		self.assertTrue(frappe.db.exists("GP Poll", poll.name))


class TestPollMutationHTTPMethods(GameplanTestCase):
	def test_poll_mutations_are_post_only(self):
		for method in (
			GPPoll.submit_vote,
			GPPoll.retract_vote,
			GPPoll.stop_poll,
			GPPoll.schedule_end,
			GPPoll.unschedule_end,
		):
			self.assertEqual(declared_http_methods(method), {"POST"})


class TestWhoMayVote(PollTestCase):
	def setUp(self):
		super().setUp()
		# A poll nobody outside the space can reach: only `member` is in this space.
		self.private_space = create_space("Locked Space", self.community, is_private=1, members=[self.member])
		self.private_discussion = create_discussion("Locked thread", self.private_space, owner=self.member)

	def private_poll(self):
		return create_poll("Ship on Friday?", self.private_discussion, owner=self.member)

	def test_any_community_member_may_read_and_vote_in_a_public_space(self):
		poll = self.poll()

		self.assert_allowed(poll, "read", self.second_member)
		self.vote(poll, self.second_member, "Yes")
		self.assertEqual(poll.total_votes, 1)

	def test_member_outside_a_private_space_cannot_read_or_vote(self):
		poll = self.private_poll()

		self.assert_not_allowed(poll, "read", self.second_member)
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc("GP Poll", poll.name).submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.total_votes, 0)

	def test_stopped_poll_does_not_leak_its_state_outside_the_space(self):
		poll = self.private_poll()
		with self.as_user(self.member):
			poll.stop_poll()

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError) as refused:
			frappe.get_doc("GP Poll", poll.name).submit_vote("Yes")
		self.assertNotIn("Poll has ended", str(refused.exception))

	def test_only_the_owner_and_moderators_may_delete_a_poll(self):
		poll = self.poll()

		self.assert_allowed(poll, "delete", self.member)  # its owner
		self.assert_allowed(poll, "delete", self.admin)  # global admin
		self.assert_not_allowed(poll, "delete", self.second_member)
		self.assert_not_allowed(poll, "delete", self.outsider)

	def test_poll_list_hides_polls_from_spaces_the_user_cannot_reach(self):
		poll = self.private_poll()
		filters = {"discussion": self.private_discussion.name}

		with self.as_user(self.member):
			visible = frappe.get_list("GP Poll", filters=filters, pluck="name")
		self.assertEqual([str(name) for name in visible], [str(poll.name)])

		with self.as_user(self.second_member):
			self.assertEqual(frappe.get_list("GP Poll", filters=filters, pluck="name"), [])


class TestGuestPollParticipation(GameplanTestCase):
	"""Guests are participants in the spaces they are granted: they may create, vote,
	and react to polls there."""

	def setUp(self):
		super().setUp()
		self.community = create_community("Guest Poll Community", members=[self.member])
		self.space = create_space("Granted Space", self.community, is_private=1, members=[self.member])
		self.other_space = create_space(
			"Ungranted Space", self.community, is_private=1, members=[self.member]
		)
		grant_guest_access(self.guest, self.space)
		self.discussion = create_discussion("Guest poll thread", self.space, owner=self.member)
		self.other_discussion = create_discussion("Closed thread", self.other_space, owner=self.member)

	def test_guest_can_create_a_poll_in_a_granted_space(self):
		with self.as_user(self.guest):
			poll = frappe.get_doc(
				doctype="GP Poll",
				title="Guest lunch poll",
				discussion=self.discussion.name,
				options=[{"title": "Yes"}, {"title": "No"}],
			).insert()

		self.assertEqual(poll.owner, self.guest.name)

	def test_guest_cannot_create_a_poll_outside_their_granted_spaces(self):
		with self.as_user(self.guest), self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				doctype="GP Poll",
				title="Hidden poll",
				discussion=self.other_discussion.name,
				options=[{"title": "Yes"}, {"title": "No"}],
			).insert()

	def test_guest_can_vote_in_a_granted_space(self):
		poll = create_poll("Lunch?", self.discussion, owner=self.member)

		with self.as_user(self.guest):
			poll.submit_vote("Yes")
		poll.reload()

		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.guest.name, "Yes")])

	def test_guest_can_react_to_a_poll_in_a_granted_space(self):
		poll = create_poll("Lunch?", self.discussion, owner=self.member)

		with self.as_user(self.guest):
			frappe.get_doc("GP Poll", poll.name).react(operations=[{"emoji": "👍", "operation": "add"}])

		poll.reload()
		self.assertEqual([(row.user, row.emoji) for row in poll.get_reactions()], [(self.guest.name, "👍")])

	def test_guest_cannot_vote_outside_their_granted_spaces(self):
		poll = create_poll("Lunch?", self.other_discussion, owner=self.member)

		with self.as_user(self.guest), self.assertRaises(frappe.PermissionError):
			poll.submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.total_votes, 0)

	def test_guest_cannot_rewrite_a_poll_they_can_vote_in(self):
		"""Voting is participation, not write access: a plain save must still be refused.

		The doc is loaded inside the guest's session on purpose — the builder's insert
		leaves `ignore_permissions` on its own doc object, so reusing it would skip the
		very check under test.
		"""
		poll = create_poll("Lunch?", self.discussion, owner=self.member)

		with self.as_user(self.guest), self.assertRaises(frappe.PermissionError):
			guest_copy = frappe.get_doc("GP Poll", poll.name)
			guest_copy.title = "Hijacked"
			guest_copy.save()

		poll.reload()
		self.assertEqual(poll.title, "Lunch?")

	def test_guest_voting_cannot_rewrite_the_poll(self):
		"""The vote save bypasses permissions, so it must carry nothing the guest sent."""
		poll = create_poll("Lunch?", self.discussion, owner=self.member)

		with self.as_user(self.guest):
			tampered = frappe.get_doc("GP Poll", poll.name)
			tampered.title = "GUEST HIJACKED"
			tampered.options[0].title = "Pwned option"
			tampered.anonymous = 1
			tampered.submit_vote("Yes")

		poll.reload()
		self.assertEqual(poll.title, "Lunch?")
		self.assertEqual([option.title for option in poll.options], ["Yes", "No"])
		self.assertFalse(poll.anonymous)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.guest.name, "Yes")])


def poll_block(title="Lunch?", options=("Pizza", "Salad"), **settings):
	draft = {"title": title, "options": [{"title": option} for option in options], **settings}
	return f'<div data-type="poll" data-poll-draft="{html.escape(json.dumps(draft))}"></div>'


class TestPollInComment(PollTestCase):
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

	def poll_of(self, comment):
		return frappe.db.get_value("GP Poll", {"comment": comment.name})

	def test_a_poll_block_creates_the_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}<p>After</p>")

		poll = frappe.get_doc("GP Poll", self.poll_of(comment))
		self.assertEqual(poll.discussion, str(self.discussion.name))
		self.assertEqual(poll.owner, self.member.name)
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])

	def test_the_block_is_stamped_with_the_poll_and_the_text_around_it_is_kept(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}<p>After</p>")

		saved = frappe.db.get_value("GP Comment", comment.name, "content")
		block = f'<div data-type="poll" data-poll="{self.poll_of(comment)}"></div>'
		self.assertEqual(saved, f"<p>Before</p>{block}<p>After</p>")
		self.assertNotIn("data-poll-draft", saved)

	def test_people_can_vote_on_a_poll_in_a_comment(self):
		comment = self.comment(poll_block())
		poll = frappe.get_doc("GP Poll", self.poll_of(comment))

		self.vote(poll, self.second_member, "Pizza")

		self.assertEqual(self.option(poll, "Pizza").votes, 1)

	def test_empty_options_are_left_out(self):
		comment = self.comment(poll_block(options=("Pizza", "Salad", "")))

		poll = frappe.get_doc("GP Poll", self.poll_of(comment))
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])

	def test_a_comment_can_be_just_a_poll(self):
		comment = self.comment(poll_block())

		self.assertTrue(self.poll_of(comment))

	def test_attached_poll_is_not_counted_as_its_own_post(self):
		comment = self.comment(f"<p>Pick one</p>{poll_block()}")

		self.discussion.reload()
		self.assertEqual(self.discussion.comments_count, 1)
		self.assertEqual(self.discussion.last_post_type, "GP Comment")
		self.assertEqual(str(self.discussion.last_post), str(comment.name))

	def test_a_comment_takes_only_one_poll(self):
		with self.assertRaises(frappe.ValidationError):
			self.comment(poll_block() + poll_block("Dinner?"))

	def test_an_incomplete_poll_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self.comment(poll_block(options=()))

	def test_a_malformed_poll_draft_is_rejected_as_invalid(self):
		for draft in ([], {"title": "Lunch?", "options": ["Pizza", "Salad"]}, {"title": "Lunch?"}):
			block = f'<div data-type="poll" data-poll-draft="{html.escape(json.dumps(draft))}"></div>'
			with self.subTest(draft=draft), self.assertRaises(frappe.ValidationError) as raised:
				self.comment(block)
			self.assertIn("Invalid poll", str(raised.exception))

	def test_editing_the_text_keeps_the_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(comment)

		self.edit(comment, frappe.db.get_value("GP Comment", comment.name, "content") + "<p>Later</p>")

		self.assertEqual(self.poll_of(comment), poll)

	def test_removing_the_block_deletes_the_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(comment)

		self.edit(comment, "<p>Before</p>")

		self.assertFalse(frappe.db.exists("GP Poll", poll))

	def test_another_member_cannot_remove_the_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(comment)

		with self.assertRaises(frappe.PermissionError) as raised:
			self.edit(comment, "<p>Before</p>", user=self.second_member)

		self.assertIn("Only the poll's owner can remove it", str(raised.exception))
		self.assertTrue(frappe.db.exists("GP Poll", poll))

	def test_another_member_can_edit_the_text_around_the_poll(self):
		comment = self.comment(f"<p>Before</p>{poll_block()}")
		poll = self.poll_of(comment)
		content = frappe.db.get_value("GP Comment", comment.name, "content")

		self.edit(comment, content + "<p>Later</p>", user=self.second_member)

		self.assertEqual(self.poll_of(comment), poll)
		self.assertIn("<p>Later</p>", frappe.db.get_value("GP Comment", comment.name, "content"))

	def test_a_poll_only_comment_still_checks_other_mandatory_fields(self):
		field = frappe.get_meta("GP Comment").get_field("deleted_at")

		with patch.object(field, "reqd", 1), self.assertRaises(frappe.MandatoryError) as raised:
			self.comment(poll_block())

		self.assertIn("deleted_at", str(raised.exception))
		self.assertNotIn("content", str(raised.exception))

	def test_a_comment_without_text_or_poll_is_still_rejected(self):
		with self.assertRaises(frappe.MandatoryError):
			self.comment("<p></p>")

	def test_a_poll_cannot_be_moved_to_another_comment(self):
		comment = self.comment(poll_block())
		poll = self.poll_of(comment)
		other = create_comment(self.discussion, owner=self.member)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			set_value("GP Poll", poll, "comment", other.name)

		self.assertEqual(str(frappe.db.get_value("GP Poll", poll, "comment")), str(comment.name))

	def test_a_standalone_poll_cannot_be_moved_into_a_comment(self):
		poll = self.poll()
		comment = create_comment(self.discussion, owner=self.member)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			set_value("GP Poll", poll.name, "comment", comment.name)

		self.assertFalse(frappe.db.get_value("GP Poll", poll.name, "comment"))

	def test_a_poll_in_a_comment_cannot_be_moved_to_another_discussion(self):
		comment = self.comment(poll_block())
		poll = self.poll_of(comment)
		other = create_discussion("Other thread", self.space, owner=self.member)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			set_value("GP Poll", poll, "discussion", other.name)

		self.assertEqual(str(frappe.db.get_value("GP Poll", poll, "discussion")), str(self.discussion.name))

	def test_a_comment_with_a_poll_cannot_be_moved_to_another_discussion(self):
		comment = self.comment(poll_block())
		poll = self.poll_of(comment)
		other = create_discussion("Other thread", self.space, owner=self.member)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError) as raised:
			set_value("GP Comment", comment.name, "reference_name", other.name)

		self.assertIn("A comment with a poll cannot be moved", str(raised.exception))
		self.assertEqual(
			str(frappe.db.get_value("GP Comment", comment.name, "reference_name")), str(self.discussion.name)
		)
		self.assertEqual(str(frappe.db.get_value("GP Poll", poll, "discussion")), str(self.discussion.name))

	def test_a_comment_without_a_poll_can_still_be_moved(self):
		comment = self.comment("<p>Hello</p>")
		other = create_discussion("Other thread", self.space, owner=self.member)

		with self.as_user(self.member):
			set_value("GP Comment", comment.name, "reference_name", other.name)

		self.assertEqual(
			str(frappe.db.get_value("GP Comment", comment.name, "reference_name")), str(other.name)
		)

	def test_a_block_pointing_at_another_poll_is_dropped(self):
		other = self.poll()

		comment = self.comment(f'<p>Copied</p><div data-type="poll" data-poll="{other.name}"></div>')

		self.assertEqual(frappe.db.get_value("GP Comment", comment.name, "content"), "<p>Copied</p>")
		self.assertTrue(frappe.db.exists("GP Poll", other.name))
		self.assertFalse(self.poll_of(comment))

	def test_a_comment_with_only_a_pasted_poll_is_rejected(self):
		other = self.poll()

		with self.assertRaises(frappe.MandatoryError):
			self.comment(f'<div data-type="poll" data-poll="{other.name}"></div>')

	def test_editing_a_comment_down_to_its_own_poll_is_allowed(self):
		comment = self.comment(f"<p>Pick one</p>{poll_block()}")
		poll = self.poll_of(comment)

		only_the_poll = f'<div data-type="poll" data-poll="{poll}"></div>'
		with self.as_user(self.member):
			set_value("GP Comment", comment.name, "content", only_the_poll)

		self.assertEqual(str(self.poll_of(comment)), str(poll))

	def test_deleting_the_comment_deletes_its_poll(self):
		comment = self.comment(poll_block())
		poll = self.poll_of(comment)

		with self.as_user(self.member):
			frappe.delete_doc("GP Comment", comment.name)

		self.assertFalse(frappe.db.exists("GP Poll", poll))

	def test_cannot_attach_a_poll_to_someone_elses_comment(self):
		comment = create_comment(self.discussion, owner=self.second_member)

		with self.as_user(self.member), self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				doctype="GP Poll",
				title="Hijack?",
				discussion=self.discussion.name,
				comment=comment.name,
				options=[{"title": "Yes"}, {"title": "No"}],
			).insert()

	def test_cannot_attach_a_poll_to_a_comment_in_another_discussion(self):
		other = create_discussion("Other thread", self.space, owner=self.member)
		comment = create_comment(other, owner=self.member)

		with self.as_user(self.member), self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				doctype="GP Poll",
				title="Elsewhere?",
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

	def test_a_poll_block_creates_the_poll_and_stamps_the_post(self):
		discussion = self.post(f"<p>Before</p>{poll_block()}<p>After</p>")

		poll = frappe.get_doc("GP Poll", self.poll_of(discussion))
		self.assertEqual((poll.owner, poll.comment), (self.member.name, None))
		self.assertEqual([option.title for option in poll.options], ["Pizza", "Salad"])
		block = f'<div data-type="poll" data-poll="{poll.name}"></div>'
		saved = frappe.db.get_value("GP Discussion", discussion.name, "content")
		self.assertEqual(saved, f"<p>Before</p>{block}<p>After</p>")

	def test_the_poll_is_not_a_post_in_the_thread(self):
		discussion = self.post(poll_block())
		discussion.reload()
		self.assertEqual(discussion.comments_count, 0)
		self.assertFalse(discussion.last_post_type)
		with self.as_user(self.second_member):
			self.assertIsNone(frappe.get_doc("GP Discussion", discussion.name).as_dict().last_unread_poll)

	def test_people_can_vote_on_it(self):
		poll = frappe.get_doc("GP Poll", self.poll_of(self.post(poll_block())))
		poll = self.vote(poll, self.second_member, "Salad")
		self.assertEqual(self.option(poll, "Salad").votes, 1)

	def test_editing_the_text_keeps_the_poll(self):
		discussion = self.post(f"<p>Hi</p>{poll_block()}")
		poll = self.poll_of(discussion)
		self.edit(discussion, f'<p>Hello</p><div data-type="poll" data-poll="{poll}"></div>')
		self.assertEqual(self.poll_of(discussion), poll)

	def test_removing_the_block_deletes_the_poll(self):
		discussion = self.post(f"<p>Hi</p>{poll_block()}")
		poll = self.poll_of(discussion)
		self.edit(discussion, "<p>Hi</p>")
		self.assertFalse(frappe.db.exists("GP Poll", poll))

	def test_the_author_can_add_a_poll_when_editing(self):
		discussion = self.post("<p>Hi</p>")
		self.edit(discussion, f"<p>Hi</p>{poll_block()}")
		self.assertTrue(self.poll_of(discussion))

	def test_another_member_cannot_add_a_poll(self):
		discussion = self.post("<p>Hi</p>")
		with self.assertRaises(frappe.PermissionError):
			self.edit(discussion, f"<p>Hi</p>{poll_block()}", user=self.second_member)

	def test_another_member_cannot_remove_the_poll(self):
		discussion = self.post(f"<p>Hi</p>{poll_block()}")
		poll = self.poll_of(discussion)
		with self.assertRaises(frappe.PermissionError) as raised:
			self.edit(discussion, "<p>Hi</p>", user=self.second_member)
		self.assertIn("Only the poll's owner can remove it", str(raised.exception))
		self.assertTrue(frappe.db.exists("GP Poll", poll))

	def test_another_member_can_edit_the_text_around_the_poll(self):
		discussion = self.post(poll_block())
		poll = self.poll_of(discussion)
		block = f'<div data-type="poll" data-poll="{poll}"></div>'
		self.edit(discussion, f"<p>Fixed a typo</p>{block}", user=self.second_member)
		self.assertEqual(self.poll_of(discussion), poll)

	def test_an_opening_post_holds_one_poll(self):
		with self.assertRaises(frappe.ValidationError) as raised:
			self.post(poll_block() + poll_block(title="Dinner?"))
		self.assertIn("only have one poll", str(raised.exception))

	def test_moving_the_discussion_keeps_its_poll(self):
		discussion = self.post(poll_block())
		poll = self.poll_of(discussion)
		other = create_space("Other Poll Space", self.community)
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", discussion.name).move_to_project(other.name)
		self.assertEqual(self.poll_of(discussion), poll)

	def test_the_poll_stays_in_its_opening_post(self):
		poll = frappe.get_doc("GP Poll", self.poll_of(self.post(poll_block())))
		for field, value in (("discussion", self.discussion.name), ("opening_post", 0)):
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
				with self.as_user(self.member):
					doc = frappe.get_doc("GP Poll", poll.name)
					doc.set(field, value)
					doc.save()

	def test_a_scheduled_post_gets_its_poll_when_it_publishes(self):
		from gameplan.gameplan.doctype.gp_draft.gp_draft import publish_due_drafts

		with self.as_user(self.member):
			draft = frappe.get_doc(
				doctype="GP Draft",
				type="Discussion",
				title="Lunch plans",
				project=self.space.name,
				content=poll_block(),
			).insert()
		frappe.db.set_value("GP Draft", draft.name, "scheduled_at", add_days(now_datetime(), -1))
		with patch("frappe.db.commit"):
			publish_due_drafts()
		poll = frappe.get_doc("GP Poll", {"opening_post": 1, "title": "Lunch?"})
		self.assertEqual(poll.owner, self.member.name)

	def test_the_block_sets_the_end_time(self):
		discussion = self.post(poll_block(stopped_at="2099-01-01 09:00:00"))
		ends_at = frappe.db.get_value("GP Poll", self.poll_of(discussion), "stopped_at")
		self.assertEqual(get_datetime(ends_at), get_datetime("2099-01-01 09:00:00"))

		for value in ("2020-01-01 09:00:00", "2099-01-01T09:00:00+05:30", "tomorrow", 5):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				self.post(poll_block(stopped_at=value))

	def test_a_post_cannot_be_scheduled_after_its_poll_ends(self):
		with self.as_user(self.member):
			draft = frappe.get_doc(
				doctype="GP Draft",
				type="Discussion",
				title="Lunch plans",
				project=self.space.name,
				content=poll_block(stopped_at="2099-01-01 09:00:00"),
			).insert()
			with self.assertRaises(frappe.ValidationError):
				draft.schedule("2099-01-01 09:00:00")
			draft.schedule("2099-01-01 08:00:00")
		self.assertTrue(draft.scheduled_at)

	def test_deleting_the_discussion_deletes_its_poll(self):
		discussion = self.post(poll_block())
		poll = self.poll_of(discussion)
		with self.as_user(self.member):
			frappe.delete_doc("GP Discussion", discussion.name)
		self.assertFalse(frappe.db.exists("GP Poll", poll))
