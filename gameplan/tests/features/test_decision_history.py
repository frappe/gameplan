import frappe

from gameplan.approval_policy import set_policy
from gameplan.approvals import decide
from gameplan.approvals import detail as submission_detail
from gameplan.approvals import queue as approval_queue
from gameplan.approvals import submit as submit_post
from gameplan.community_bans import set_ban
from gameplan.gameplan.doctype.gp_moderation_log.patches.backfill_decisions import execute as backfill
from gameplan.moderation import community_bans, removed_content
from gameplan.moderation_history import history
from gameplan.reporting import detail, resolve
from gameplan.reporting import queue as report_queue
from gameplan.reporting import submit as submit_report
from gameplan.reporting_bulk import preview as bulk_preview
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_comment, create_community, create_discussion, create_space
from gameplan.watched_words import add as add_word
from gameplan.watched_words import rules as word_rules


class TestDecisionHistory(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community(
			"Decisions", members=[self.member, self.second_member, self.outsider]
		)
		self.community.set_member_moderator(self.outsider.name, 1)
		self.space = create_space("Decisions Space", self.community)
		self.discussion = create_discussion("Reported topic", self.space, owner=self.member)
		self.reply = create_comment(self.discussion, content="Reported reply", owner=self.member)
		set_policy(self.community.name, 3)

	def entries(self, **filters):
		with self.as_user(self.outsider):
			return history(self.community.name, **filters)["items"]

	def held_post(self):
		with self.as_user(self.member):
			return submit_post(
				"GP Discussion",
				frappe.generate_hash(),
				"<p>Held words</p>",
				project=str(self.space.name),
				title="A held discussion",
			)["name"]

	def decide_post(self, name, decision, note=""):
		with self.as_user(self.outsider):
			decide(name, decision, str(submission_detail(name).modified), note)

	def review(self, doc):
		with self.as_user(self.second_member):
			report = submit_report(doc.doctype, str(doc.name), "Spam")["name"]
		return frappe.db.get_value("GP Report", report, "review")

	def resolve_review(self, review, decision):
		with self.as_user(self.outsider):
			version = detail(self.community.name, review)["current"]["version"]
			resolve(self.community.name, review, decision, "Reviewed", version)

	def test_approval_decisions_show_under_approvals(self):
		name = self.held_post()
		self.decide_post(name, "Reject", "Needs more detail")
		[row] = self.entries(kind="approval")
		self.assertEqual(
			(row.action, row.reason, row.owner, row.author, row.submission_kind, row.submission_title),
			(
				"Reject",
				"Needs more detail",
				self.outsider.name,
				self.member.name,
				"Discussion",
				"A held discussion",
			),
		)
		self.assertIn(row.name, [entry.name for entry in self.entries()])
		self.assertEqual(self.entries(kind="report"), [])

	def test_each_report_decision_is_one_row_under_reports(self):
		dismissed = self.review(self.reply)
		hidden = self.review(self.discussion)
		self.resolve_review(dismissed, "Dismiss")
		self.resolve_review(hidden, "Hide")
		rows = self.entries(kind="report")
		self.assertEqual(
			[(row.action, row.review) for row in rows], [("Hide", hidden), ("Dismiss", dismissed)]
		)
		self.assertEqual([row.review_decision for row in rows], ["Hide", "Dismiss"])
		self.assertEqual(
			frappe.db.count("GP Moderation Log", {"discussion": str(self.discussion.name), "action": "Hide"}),
			1,
		)
		self.assertEqual(self.entries(kind="approval"), [])

	def test_backfill_logs_past_decisions_once(self):
		name = self.held_post()
		self.decide_post(name, "Approve")
		hidden = self.review(self.discussion)
		self.resolve_review(hidden, "Hide")
		frappe.db.delete("GP Moderation Log", {"submission": name})
		frappe.db.set_value("GP Moderation Log", {"review": hidden}, "review", None)
		backfill()
		backfill()
		submission = frappe.db.get_value("GP Submission", name, ["decided_by", "decided_at"], as_dict=True)
		logs = frappe.get_all("GP Moderation Log", {"submission": name}, ["action", "owner", "creation"])
		self.assertEqual(
			[(log.action, log.owner, log.creation) for log in logs],
			[("Approve", submission.decided_by, submission.decided_at)],
		)
		self.assertEqual(
			frappe.get_all("GP Moderation Log", {"discussion": str(self.discussion.name)}, pluck="review"),
			[hidden],
		)

	def test_all_communities_combine_only_communities_you_moderate(self):
		other = create_community("Decisions two", members=[self.member, self.second_member, self.outsider])
		other.set_member_moderator(self.outsider.name, 1)
		other_space = create_space("Decisions two Space", other)
		other_post = create_discussion("Other reported topic", other_space, owner=self.member)
		unmoderated = create_community("Decisions three", members=[self.member, self.second_member])
		hidden_post = create_discussion(
			"Unmoderated topic", create_space("Decisions three Space", unmoderated), owner=self.member
		)
		set_policy(other.name, 3)
		reviews = {self.review(post) for post in (self.discussion, other_post, hidden_post)}
		with self.as_user(self.member):
			held = submit_post(
				"GP Discussion",
				frappe.generate_hash(),
				"<p>Held words</p>",
				project=str(other_space.name),
				title="Held elsewhere",
			)["name"]
		with self.as_user(self.outsider):
			rows = report_queue(all_communities=1)["items"]
			[submission] = approval_queue(all_communities=1)["items"]
		self.assertEqual(
			{(row.reference_name, row.community) for row in rows},
			{(str(self.discussion.name), self.community.name), (str(other_post.name), other.name)},
		)
		self.assertTrue({row.name for row in rows} < reviews)
		self.assertEqual((submission.name, submission.community), (held, other.name))
		other_review = next(row.name for row in rows if row.community == other.name)
		with self.as_user(self.outsider):
			version = detail(other.name, other_review)["current"]["version"]
			resolve(other.name, other_review, "Hide", "Reviewed", version)
			[row] = history(all_communities=1, kind="report")["items"]
		self.assertEqual((row.action, row.community), ("Hide", other.name))
		with self.as_user(self.member):
			for call in (report_queue, approval_queue, history):
				with self.subTest(call=call.__name__), self.assertRaises(frappe.PermissionError):
					call(all_communities=1)

	def test_removed_bans_words_and_bulk_review_combine_every_community_you_moderate(self):
		other = create_community("Removed two", members=[self.member, self.second_member, self.outsider])
		other.set_member_moderator(self.outsider.name, 1)
		other_space = create_space("Removed two Space", other)
		other_post = create_discussion("Other removed topic", other_space, owner=self.member)
		unmoderated = create_community("Removed three", members=[self.member, self.second_member])
		unseen = create_discussion(
			"Unmoderated removed topic", create_space("Removed three Space", unmoderated), owner=self.member
		)
		reviews = [self.review(post) for post in (self.discussion, other_post)]
		for post in (self.discussion, other_post, unseen):
			post.hide("Off topic")
		for community in (self.community, other, unmoderated):
			set_ban(community.name, self.second_member.name, 1, "Spam")
		for community in (self.community, other, unmoderated):
			add_word(community.name, "Block", f"word-{community.name}")
		with self.as_user(self.outsider):
			removed = removed_content(all_communities=1)["items"]
			bans = community_bans(all_communities=1)
		self.assertEqual(
			{(row.name, row.community) for row in removed},
			{(self.discussion.name, self.community.name), (other_post.name, other.name)},
		)
		self.assertEqual(
			{(row.user, row.community) for row in bans},
			{(self.second_member.name, self.community.name), (self.second_member.name, other.name)},
		)
		self.community.set_member_admin(self.outsider.name, 1)
		with self.as_user(self.outsider):
			words = word_rules(all_communities=1)["items"]
		self.assertEqual([row.community for row in words], [self.community.name])
		for post in (self.discussion, other_post):
			post.reload()
			post.restore("Back")
		with self.as_user(self.outsider):
			items = bulk_preview(reviews=reviews, all_communities=1)
		self.assertEqual({item.get("community") for item in items}, {self.community.name, other.name})
		with self.as_user(self.member):
			for call in (removed_content, community_bans, word_rules):
				with self.subTest(call=call.__name__), self.assertRaises(frappe.PermissionError):
					call(all_communities=1)
