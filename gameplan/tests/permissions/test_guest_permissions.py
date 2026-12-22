# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""What a guest can reach and do.

A guest never joins a community. Their access is exactly the spaces they were granted.

Rule (Faris, 2026-07-24 and 2026-09-19): in a granted space a guest comments, replies,
reacts, votes, starts discussions and polls, and edits or deletes what they wrote. They
never edit or delete anyone else's content, never create pages or tasks, and never move,
pin, archive or manage anything. Outside their granted spaces they get nothing.

Permission model (see gameplan/permissions.py): the doctype `write` permission means "may
interact with this document", and anyone who can reach the space holds it, guests
included. That is what lets a guest call react(). Editing someone else's content is a
separate rule (can_edit_content), enforced on the changed document at save time.

The guest is set up the way production does it: granted, then joined. Joining adds a
GP Member row, which once made can_manage_space answer True for a guest.
"""

from unittest.mock import patch

import frappe
from frappe.client import set_value

from gameplan import permissions
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.gameplan.doctype.gp_discussion.gp_discussion import move_discussions
from gameplan.gameplan.doctype.gp_project.gp_project import mark_all_as_read, track_visits
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_guest,
	create_page,
	create_poll,
	create_space,
	create_task,
	grant_guest_access,
)
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS

REACTION_ADD = [{"emoji": "\U0001f44d", "operation": "add"}]


class TestGuestPermissions(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Guest Rule Community", members=[self.member])
		self.other_community = create_community("Guest Rule Other Community", members=[self.member])
		self.space = self.private_space("Guest Rule Space")
		self.second_space = self.private_space("Guest Rule Second Space")
		self.public_space = create_space("Guest Rule Public Space", self.community)
		self.ungranted_space = self.private_space("Guest Rule Ungranted Space")
		for space in (self.space, self.second_space):
			grant_guest_access(self.guest, space)
			with self.as_user(self.guest):
				frappe.get_doc("GP Project", space.name).join()

		self.member_discussion = create_discussion("Member thread", self.space, owner=self.member)
		self.member_comment = create_comment(self.member_discussion, owner=self.member)
		self.guest_discussion = create_discussion("Guest thread", self.space, owner=self.guest)
		self.second_discussion = create_discussion("Second thread", self.second_space, owner=self.member)
		self.ungranted_discussion = create_discussion(
			"Ungranted thread", self.ungranted_space, owner=self.member
		)

	def private_space(self, title):
		return create_space(title, self.community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member])

	def run_doc_method(self, doc, method, **kwargs):
		"""Call a whitelisted document method the way the v2 POST route does."""
		doc.check_permission("write")
		return getattr(doc, method)(**kwargs)

	def as_guest(self, doctype, name):
		"""Load a document inside the guest's session, so its save runs their checks."""
		return frappe.get_doc(doctype, name)

	def stored(self, doc):
		return frappe.get_doc(doc.doctype, doc.name)

	def assert_denied(self, action, *args, **kwargs):
		with self.as_user(self.guest), self.assertRaises(frappe.PermissionError):
			action(*args, **kwargs)

	def test_a_guest_write_check_reads_the_stored_comment_once(self):
		comment = frappe.get_doc("GP Comment", self.member_comment.name)

		with patch("gameplan.permissions._stored_version", wraps=permissions._stored_version) as stored:
			allowed = permissions.can_write_content(self.guest.name, comment)

		self.assertTrue(allowed)
		self.assertEqual(stored.call_count, 1)

	def test_a_guest_reaches_only_granted_spaces_and_their_communities(self):
		self.assertTrue(
			frappe.db.exists(
				"GP Member", {"parenttype": "GP Project", "parent": self.space.name, "user": self.guest.name}
			),
			"the guest joined the space, as in production",
		)
		# A public space is still invisible: guests get grants, not community membership.
		self.assert_allowed(self.space, "read", self.guest)
		self.assert_not_allowed(self.public_space, "read", self.guest)

		# The sidebar is a GP Project list, so the grant has to hold at query level too.
		# Expected sets come from the guest's own grants, so they stay exact on a shared
		# site that holds other committed GP Guest Access rows.
		granted = {
			str(space)
			for space in frappe.get_all("GP Guest Access", {"user": self.guest.name}, pluck="project")
		}
		with self.as_user(self.guest):
			rows = get_client_list(doctype="GP Project", fields=["name", "team.title as team_title"], limit=0)
		self.assertEqual({str(row.name) for row in rows}, granted)
		self.assertEqual(
			{row.team_title for row in rows if str(row.name) == str(self.space.name)}, {self.community.title}
		)

		# A guest's communities are derived from their grants. Unfiltered, this would hand
		# a guest the title of every community on the site.
		ungranted_community = create_community("Guest Ungranted Community", members=[self.member])
		create_space("Guest Ungranted Community Space", ungranted_community)
		other_guest = create_guest("second_guest@example.com", "Second Guest")
		other_community = create_community("Second Guest Community")
		grant_guest_access(
			other_guest,
			create_space("Second Guest Space", other_community, visibility=VISIBILITY_MEMBER_ACCESS),
		)
		private_community = create_community(
			"Guest Private Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		grant_guest_access(
			self.guest,
			create_space(
				"Guest Private Community Space", private_community, visibility=VISIBILITY_MEMBER_ACCESS
			),
		)
		granted = frappe.get_all("GP Guest Access", {"user": self.guest.name}, pluck="project")
		expected = set(frappe.get_all("GP Project", {"name": ["in", granted]}, pluck="team"))
		with self.as_user(self.guest):
			communities = set(frappe.get_list("GP Team", pluck="name", limit_page_length=0))
			# Passing the read gate is not enough: the API has to serialize it too.
			self.assertEqual(
				frappe.get_doc("GP Team", private_community.name).as_dict().name, private_community.name
			)
		with self.as_user(other_guest):
			other_communities = set(frappe.get_list("GP Team", pluck="name", limit_page_length=0))
		self.assertEqual(communities, expected)
		self.assertTrue({self.community.name, private_community.name} <= communities)
		self.assertFalse({ungranted_community.name, other_community.name} & communities)
		self.assertIn(other_community.name, other_communities)
		self.assertNotIn(self.community.name, other_communities)
		self.assert_allowed(self.community, "read", self.guest)
		self.assert_not_allowed(ungranted_community, "read", self.guest)

		# The feed drops posts from spaces they were never granted, even public ones.
		public_post = create_discussion("Public post", self.public_space, owner=self.member)
		with self.as_user(self.guest):
			feed = {row.name for row in get_discussions(limit=20)}
		self.assertIn(self.member_discussion.name, feed)
		self.assertNotIn(public_post.name, feed)
		self.assertNotIn(self.ungranted_discussion.name, feed)

	def test_a_guest_cannot_manage_spaces_or_communities(self):
		self.assert_not_allowed(self.space, "write", self.guest)
		self.assert_not_allowed(self.space, "delete", self.guest)

		def space():
			return frappe.get_doc("GP Project", self.space.name)

		self.assert_denied(lambda: space().move_to_team(self.other_community.name))
		self.assert_denied(lambda: self.run_doc_method(space(), "archive"))
		self.assert_denied(lambda: space().archive())
		self.assert_denied(lambda: space().add_member(self.second_member.name))
		self.assert_denied(lambda: space().remove_member(self.member.name))
		self.assert_denied(
			lambda: frappe.get_doc("GP Project", self.second_space.name).merge_with_project(self.space.name)
		)
		self.assert_denied(frappe.delete_doc, "GP Project", self.space.name)
		for fieldname, value in (
			("title", "Renamed by guest"),
			("icon", "lucide-star"),
			("visibility", VISIBILITY_GENERAL),
		):
			with self.subTest(fieldname=fieldname):
				self.assert_denied(lambda f=fieldname, v=value: space().update({f: v}).save())
				self.assert_denied(set_value, "GP Project", self.space.name, fieldname, value)

		stored = self.stored(self.space)
		self.assertEqual(stored.title, "Guest Rule Space")
		self.assertEqual(stored.visibility, VISIBILITY_MEMBER_ACCESS)
		self.assertEqual(stored.team, self.community.name)
		self.assertIsNone(stored.archived_at)
		members = {row.user for row in stored.members}
		self.assertIn(self.member.name, members)
		self.assertNotIn(self.second_member.name, members)
		self.assertTrue(frappe.db.exists("GP Project", self.second_space.name))

		space().archive()
		self.assert_denied(lambda: space().unarchive())
		self.assertIsNotNone(self.stored(self.space).archived_at)
		space().unarchive()

		# Members are permissive by design: the guest rule must not narrow them.
		self.assert_allowed(self.space, "write", self.member)
		with self.as_user(self.member):
			space().archive()
			space().unarchive()

		# An admin row alone must not make a guest a community admin. The community-admin
		# methods check can_manage_community directly, not the role layer.
		community = frappe.get_doc("GP Team", self.community.name)
		community.append("members", {"user": self.guest.name, "is_admin": 1})
		community.save(ignore_permissions=True)
		other_guest = create_guest("second_guest@example.com", "Second Guest")
		grant_guest_access(other_guest, self.second_space)
		self.assert_not_allowed(community, "write", self.guest)
		self.assert_denied(
			lambda: frappe.get_doc("GP Team", self.community.name).remove_guest_access(other_guest.name)
		)
		self.assertTrue(
			frappe.db.exists("GP Guest Access", {"user": other_guest.name, "project": self.second_space.name})
		)

	def test_a_guest_cannot_move_or_pin_content(self):
		def own_discussion():
			return frappe.get_doc("GP Discussion", self.guest_discussion.name)

		self.assert_denied(
			lambda: self.run_doc_method(own_discussion(), "move_to_project", project=self.second_space.name)
		)
		self.assert_denied(lambda: own_discussion().update({"project": self.second_space.name}).save())
		self.assert_denied(
			set_value, "GP Discussion", self.guest_discussion.name, "project", self.second_space.name
		)
		with self.as_user(self.guest):
			result = move_discussions(
				[
					{"name": discussion.name, "project": self.second_space.name}
					for discussion in (self.guest_discussion, self.member_discussion)
				]
			)
		self.assertEqual(result["moved"], [])
		self.assertEqual(
			{row["name"] for row in result["failed"]},
			{self.guest_discussion.name, self.member_discussion.name},
		)

		page = create_page("Guest page", self.space, owner=self.guest)
		task = create_task("Guest task", self.space, owner=self.guest)
		for doc in (page, task):
			with self.subTest(doctype=doc.doctype):
				self.assert_denied(set_value, doc.doctype, doc.name, "project", self.second_space.name)
		comment = create_comment(self.guest_discussion, owner=self.guest)
		poll = create_poll("Guest poll", self.guest_discussion, owner=self.guest)
		self.assert_denied(
			set_value, "GP Comment", comment.name, "reference_name", self.second_discussion.name
		)
		self.assert_denied(set_value, "GP Poll", poll.name, "discussion", self.second_discussion.name)

		for doc in (self.guest_discussion, self.member_discussion, page, task):
			self.assertEqual(str(self.stored(doc).project), str(self.space.name))
		self.assertEqual(str(self.stored(comment).reference_name), str(self.guest_discussion.name))
		self.assertEqual(str(self.stored(poll).discussion), str(self.guest_discussion.name))

		self.assert_denied(lambda: self.run_doc_method(own_discussion(), "pin_discussion"))
		self.assertIsNone(self.stored(self.guest_discussion).pinned_at)
		with self.as_user(self.member):
			own_discussion().pin_discussion()
		self.assert_denied(lambda: own_discussion().unpin_discussion())
		self.assertIsNotNone(self.stored(self.guest_discussion).pinned_at)

		# A member still moves and pins anyone's discussion.
		for space in (self.space, self.second_space):
			frappe.get_doc("GP Project", space.name).add_member_row(self.second_member.name)
		with self.as_user(self.second_member):
			own_discussion().unpin_discussion()
			own_discussion().pin_discussion()
			own_discussion().move_to_project(self.second_space.name)
		self.assertIsNotNone(self.stored(self.guest_discussion).pinned_at)
		self.assertEqual(str(self.stored(self.guest_discussion).project), str(self.second_space.name))

	def test_a_guest_participates_in_granted_spaces(self):
		# write == "may interact": the gate react() and the other participation methods
		# pass through holds for a guest on a member's post.
		self.assert_allowed(self.member_discussion, "write", self.guest)
		handle = frappe.db.get_value("GP User Profile", {"user": self.member.name})
		mentions = (
			f'<blockquote data-rich-quote-id="1" data-author="{handle}"><p>quoted</p></blockquote>'
			f'<p><span data-type="mention" data-id="{handle}" data-label="M">@M</span> '
			f'<span data-type="mention" data-id="{self.admin.name}" data-label="A">@A</span></p>'
		)
		poll = create_poll("Lunch?", self.member_discussion, owner=self.member)

		with self.as_user(self.guest):
			replies = [
				frappe.get_doc(
					doctype="GP Comment",
					reference_doctype="GP Discussion",
					reference_name=discussion.name,
					content=mentions,
				).insert()
				for discussion in (self.member_discussion, self.guest_discussion)
			]
			started = frappe.get_doc(
				doctype="GP Discussion", title="Guest question", content=mentions, project=self.space.name
			).insert()
			draft = frappe.get_doc(
				doctype="GP Draft",
				type="Discussion",
				title="Guest draft",
				content="<p>Drafted by the guest</p>",
				project=self.space.name,
			).insert()
			# The new-discussion page posts through GPDraft.publish.
			self.run_doc_method(draft, "publish")
			for doc in (self.member_discussion, self.member_comment):
				self.run_doc_method(self.as_guest(doc.doctype, doc.name), "react", operations=REACTION_ADD)
			self.run_doc_method(self.as_guest("GP Poll", poll.name), "submit_vote", option="Yes")

			discussion = self.as_guest("GP Discussion", self.member_discussion.name)
			self.run_doc_method(discussion, "add_bookmark")
			self.run_doc_method(discussion, "track_visit")
			self.run_doc_method(discussion, "mark_as_unread")
			self.run_doc_method(discussion, "remove_bookmark")
			track_visits([self.space.name])
			mark_all_as_read([self.space.name])

		for doc in (*replies, started):
			with self.subTest(doctype=doc.doctype):
				self.assertEqual(doc.owner, self.guest.name)
				# People a guest names by profile handle are stored as user IDs.
				stored = frappe.db.get_value(doc.doctype, doc.name, "content")
				self.assertIn(f'data-author="{self.member.name}"', stored)
				self.assertIn(f'data-id="{self.member.name}"', stored)
				self.assertIn(f'data-id="{self.admin.name}"', stored)
				self.assertNotIn(f'"{handle}"', stored)
		self.assertEqual(str(started.project), str(self.space.name))
		self.assertEqual(
			frappe.db.get_value("GP Discussion", {"title": "Guest draft"}, "owner"), self.guest.name
		)
		for doc in (self.member_discussion, self.member_comment):
			self.assertIn(self.guest.name, {r.user for r in self.stored(doc).get_reactions()})
		self.assertEqual([(v.user, v.option) for v in self.stored(poll).votes], [(self.guest.name, "Yes")])
		guest_filter = {"discussion": self.member_discussion.name, "user": self.guest.name}
		self.assertFalse(frappe.db.exists("GP Bookmark", guest_filter))
		self.assertTrue(frappe.db.exists("GP Discussion Visit", guest_filter))
		self.assertTrue(
			frappe.db.get_value(
				"GP Project Visit", {"project": self.space.name, "user": self.guest.name}, "mark_all_read_at"
			)
		)

	def test_a_guest_edits_closes_and_deletes_only_their_own_content(self):
		own_comment = create_comment(self.member_discussion, owner=self.guest)
		own_poll = create_poll("Guest poll", self.member_discussion, owner=self.guest)
		with self.as_user(self.guest):
			discussion = self.as_guest("GP Discussion", self.guest_discussion.name)
			discussion.title = "Guest thread, edited"
			discussion.save()
			comment = self.as_guest("GP Comment", own_comment.name)
			comment.content = "<p>Edited comment</p>"
			comment.save()
			self.run_doc_method(
				self.as_guest("GP Discussion", self.guest_discussion.name), "close_discussion"
			)
			self.assertIsNotNone(self.stored(self.guest_discussion).closed_at)
			self.run_doc_method(
				self.as_guest("GP Discussion", self.guest_discussion.name), "reopen_discussion"
			)
		self.assertEqual(self.stored(self.guest_discussion).title, "Guest thread, edited")
		self.assertIsNone(self.stored(self.guest_discussion).closed_at)
		self.assertIn("Edited comment", self.stored(own_comment).content)

		# Holding `write` lets a guest interact with a member's post, not change it.
		for doc, field in ((self.member_discussion, "title"), (self.member_comment, "content")):
			with self.subTest(edit=doc.doctype):
				self.assert_denied(
					lambda d=doc, f=field: self.as_guest(d.doctype, d.name).update({f: "Tampered"}).save()
				)
		self.assert_denied(
			lambda: self.run_doc_method(
				self.as_guest("GP Discussion", self.member_discussion.name), "close_discussion"
			)
		)
		self.assert_not_allowed(self.member_discussion, "delete", self.guest)
		for doc in (self.member_comment, self.member_discussion):
			with self.subTest(delete=doc.doctype):
				self.assert_denied(frappe.delete_doc, doc.doctype, doc.name)
		page = create_page("Guest page", self.space, owner=self.guest)
		task = create_task("Guest task", self.space, owner=self.guest)
		for doc in (page, task):
			with self.subTest(delete_own=doc.doctype):
				self.assert_denied(frappe.delete_doc, doc.doctype, doc.name)
		for doc in (self.member_comment, self.member_discussion, page, task):
			self.assertTrue(frappe.db.exists(doc.doctype, doc.name))
		self.assertIsNone(self.stored(self.member_discussion).closed_at)
		self.assertEqual(self.stored(self.member_discussion).title, "Member thread")

		# A member may still edit another member's post: the rule narrows guests only.
		frappe.get_doc("GP Project", self.space.name).add_member_row(self.second_member.name)
		with self.as_user(self.second_member):
			frappe.get_doc("GP Discussion", self.member_discussion.name).update(
				{"title": "Edited by a member"}
			).save()
		self.assertEqual(self.stored(self.member_discussion).title, "Edited by a member")

		# Deleting their own discussion takes other people's replies, polls, visits and
		# activity with it.
		reply = create_comment(self.guest_discussion, owner=self.member)
		member_poll = create_poll("Member poll", self.guest_discussion, owner=self.member)
		with self.as_user(self.member):
			frappe.get_doc("GP Discussion", self.guest_discussion.name).track_visit()
		with self.as_user(self.guest):
			frappe.delete_doc("GP Comment", own_comment.name)
			frappe.delete_doc("GP Poll", own_poll.name)
			# Closing logs a GP Activity row, which the delete has to take with it.
			frappe.get_doc("GP Discussion", self.guest_discussion.name).close_discussion()
			frappe.delete_doc("GP Discussion", self.guest_discussion.name)
		for doc in (own_comment, own_poll, self.guest_discussion, reply, member_poll):
			self.assertFalse(frappe.db.exists(doc.doctype, doc.name), doc.doctype)
		self.assertFalse(
			frappe.db.exists(
				"GP Activity",
				{"reference_doctype": "GP Discussion", "reference_name": self.guest_discussion.name},
			)
		)

	def test_a_guest_gets_nothing_outside_granted_spaces_and_creates_no_pages_or_tasks(self):
		self.assert_not_allowed(self.ungranted_discussion, "write", self.guest)
		for doctype, values in (
			(
				"GP Discussion",
				{"title": "Blocked", "content": "<p>No</p>", "project": self.ungranted_space.name},
			),
			(
				"GP Comment",
				{
					"reference_doctype": "GP Discussion",
					"reference_name": self.ungranted_discussion.name,
					"content": "Blocked",
				},
			),
			(
				"GP Poll",
				{
					"title": "Hidden poll",
					"discussion": self.ungranted_discussion.name,
					"options": [{"title": "Yes"}, {"title": "No"}],
				},
			),
			("GP Page", {"title": "Blocked", "project": self.space.name}),
			("GP Task", {"title": "Blocked", "project": self.space.name}),
		):
			with self.subTest(create=doctype):
				self.assert_denied(lambda d=doctype, v=values: frappe.get_doc(doctype=d, **v).insert())

		self.assert_denied(
			lambda: self.as_guest("GP Discussion", self.ungranted_discussion.name).react(
				operations=REACTION_ADD
			)
		)
		poll = create_poll("Lunch?", self.ungranted_discussion, owner=self.member)
		self.assert_denied(poll.submit_vote, "Yes")
		self.assertEqual(self.stored(poll).total_votes, 0)

	def test_a_guest_creates_votes_and_reacts_on_polls_without_rewriting_them(self):
		with self.as_user(self.guest):
			own = frappe.get_doc(
				doctype="GP Poll",
				title="Guest lunch poll",
				discussion=self.member_discussion.name,
				options=[{"title": "Yes"}, {"title": "No"}],
			).insert()
		self.assertEqual(own.owner, self.guest.name)

		poll = create_poll("Lunch?", self.member_discussion, owner=self.member)
		with self.as_user(self.guest):
			self.as_guest("GP Poll", poll.name).react(operations=REACTION_ADD)
			# The vote save bypasses permissions, so it must carry nothing else the guest sent.
			tampered = self.as_guest("GP Poll", poll.name)
			tampered.title = "GUEST HIJACKED"
			tampered.options[0].title = "Pwned option"
			tampered.anonymous = 1
			tampered.submit_vote("Yes")
		# Voting is participation, not write access: a plain save is still refused. The doc
		# is loaded in the guest's session, because the builder's own doc skips the check.
		self.assert_denied(lambda: self.as_guest("GP Poll", poll.name).update({"title": "Hijacked"}).save())

		poll.reload()
		self.assertEqual(poll.title, "Lunch?")
		self.assertEqual([option.title for option in poll.options], ["Yes", "No"])
		self.assertFalse(poll.anonymous)
		self.assertEqual([(v.user, v.option) for v in poll.votes], [(self.guest.name, "Yes")])
		self.assertEqual(
			[(row.user, row.emoji) for row in poll.get_reactions()], [(self.guest.name, "\U0001f44d")]
		)
