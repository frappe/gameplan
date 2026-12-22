# Copyright (c) 2022, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Space (GP Project) behaviour: activity and search scoping, archiving, moving between
communities, membership and guest invitations, read state and unread counts, and merging."""

from unittest.mock import patch

import frappe

from gameplan.gameplan.doctype.gp_project.gp_project import (
	DEFAULT_SPACE_ICON,
	GPProject,
	get_activity,
	get_joined_spaces,
	get_unread_count,
	join_spaces,
	leave_spaces,
	mark_all_as_read,
	track_visits,
)
from gameplan.search_sqlite import GameplanSearch
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_community,
	create_discussion,
	create_page,
	create_space,
	create_task,
	duplicate_inserts_raise,
	grant_guest_access,
)
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
)

OLD_TIMESTAMP = "2026-01-01 00:00:00"


def is_space_member(space, user):
	return bool(
		frappe.db.exists("GP Member", {"parenttype": "GP Project", "parent": space.name, "user": user.name})
	)


def space_members(space):
	"""Members other than Administrator, whom the space adds as its creator in the fixtures."""
	return frappe.get_all(
		"GP Member",
		filters={"parenttype": "GP Project", "parent": space.name, "user": ("!=", "Administrator")},
		pluck="user",
	)


def visit_of(space, user, fields=("last_visit", "mark_all_read_at")):
	return frappe.db.get_value(
		"GP Project Visit", {"user": user.name, "project": space.name}, list(fields), as_dict=True
	)


def visit_count(space, user):
	return frappe.db.count("GP Project Visit", {"user": user.name, "project": space.name})


def is_later(value, than):
	return frappe.utils.get_datetime(value) > frappe.utils.get_datetime(than)


class TestSpaceDocument(GameplanTestCase):
	def test_search_and_activity_reach_only_the_spaces_a_member_can_open(self):
		community = create_community("Activity Community", members=[self.member])
		public = create_space("Public Activity Space", community)
		private = create_space("Private Activity Space", community, visibility=VISIBILITY_MEMBER_ACCESS)
		silent = create_space("Silent Activity Space", community)

		older = create_discussion("Older Activity", public)
		latest = create_discussion("Latest Activity", public)
		hidden = create_discussion("Private Activity", private)
		unknown = create_discussion("Unknown Activity", silent)
		frappe.db.set_value("GP Discussion", older.name, "last_post_at", "2026-01-01 10:00:00")
		frappe.db.set_value("GP Discussion", latest.name, "last_post_at", "2026-01-02 10:00:00")
		frappe.db.set_value("GP Discussion", hidden.name, "last_post_at", "2026-01-03 10:00:00")
		frappe.db.set_value("GP Discussion", unknown.name, "last_post_at", None)

		with self.as_user(self.member):
			searchable = GameplanSearch()._get_accessible_projects()
			activity = get_activity()

		self.assertIn(str(public.name), searchable)
		self.assertNotIn(str(private.name), searchable)
		self.assertEqual(str(activity[str(public.name)]), "2026-01-02 10:00:00")
		self.assertNotIn(str(private.name), activity)
		# A NULL max timestamp is "no activity", not activity at an unknown time. `str(None)`
		# sorts above the `""` seed, so a comparison-first guard would publish "None" as the
		# space's last activity and the sidebar would sort on it.
		self.assertNotIn(str(silent.name), activity)

		private.add_member(self.member.name)
		with self.as_user(self.member):
			self.assertIn(str(private.name), GameplanSearch()._get_accessible_projects())

	def test_content_counts_follow_deletions_and_icons_must_be_lucide(self):
		community = create_community("Counted Community", members=[self.member])
		space = create_space("Counted Space", community)
		discussion = create_discussion("Counted Discussion", space)
		create_discussion("Kept Discussion", space)
		task = create_task("Counted Task", space)
		create_task("Kept Task", space)

		def count(field):
			return frappe.db.get_value("GP Project", space.name, field)

		self.assertEqual((count("discussions_count"), count("tasks_count")), (2, 2))
		frappe.delete_doc("GP Discussion", discussion.name)
		frappe.delete_doc("GP Task", task.name)
		self.assertEqual((count("discussions_count"), count("tasks_count")), (1, 1))

		for icon, kept in (("lucide-rocket", "lucide-rocket"), ("rocket", DEFAULT_SPACE_ICON)):
			with self.subTest(icon=icon):
				iconed = frappe.get_doc(
					doctype="GP Project", title=f"{icon} Icon Space", team=community.name, icon=icon
				).insert(ignore_permissions=True)
				self.assertEqual(iconed.icon, kept)

	def test_archiving_deletes_everyones_pins_and_unarchiving_does_not_restore_them(self):
		"""A pin outliving its Space is a sidebar entry pointing at something the SPA will
		not open, so `archive` must clear every user's pin, not just the archiver's.

		Unarchiving brings none back: re-creating them would have to invent a sidebar
		position for every affected user, and re-pinning is one click.
		"""
		community = create_community("Archive Community", members=[self.member, self.second_member])
		space = create_space("Archive Space", community, members=[self.member, self.second_member])

		pins = []
		for user in (self.admin, self.second_member):
			# GPPinnedProject.before_insert stamps the session user as the pin's owner.
			with self.as_user(user):
				pins.append(
					frappe.get_doc(doctype="GP Pinned Project", project=space.name).insert(
						ignore_permissions=True
					)
				)

		with self.as_user(self.admin):
			frappe.get_doc("GP Project", space.name).archive()

		self.assertTrue(frappe.db.get_value("GP Project", space.name, "archived_at"))
		for pin in pins:
			self.assertFalse(frappe.db.exists("GP Pinned Project", pin.name))

		with self.as_user(self.admin):
			frappe.get_doc("GP Project", space.name).unarchive()

		self.assertIsNone(frappe.db.get_value("GP Project", space.name, "archived_at"))
		self.assertFalse(frappe.db.exists("GP Pinned Project", {"project": space.name}))


class TestMovingASpace(GameplanTestCase):
	def team_of(self, space):
		return frappe.db.get_value("GP Project", space.name, "team")

	def test_moving_retags_only_the_spaces_own_content(self):
		"""`team` is denormalised onto every doctype in PROJECT_TEAM_DOCTYPES, so the move
		rewrites those rows, and only the ones belonging to the Space that moved."""
		origin = create_community("Move Origin Community", members=[self.member])
		destination = create_community("Move Destination Community", members=[self.member])
		space = create_space("Moving Space", origin)
		sibling = create_space("Staying Space", origin)

		def content(space):
			# Seeded directly because nothing writes `team` on insert. Without it the
			# "other Spaces are untouched" check would compare NULL with NULL and hold
			# however wide the update ran.
			rows = {
				"GP Discussion": create_discussion(f"{space.title} Discussion", space).name,
				"GP Task": create_task(f"{space.title} Task", space).name,
				"GP Page": create_page(f"{space.title} Page", space).name,
			}
			for doctype, name in rows.items():
				frappe.db.set_value(doctype, name, "team", space.team, update_modified=False)
			return rows

		def teams(rows):
			return {doctype: frappe.db.get_value(doctype, name, "team") for doctype, name in rows.items()}

		moved = content(space)
		untouched = content(sibling)

		# Moving into the Community it is already in writes nothing. The Space's own
		# `modified` is the only witness, since every column would be set to the value it
		# already holds.
		before = frappe.db.get_value("GP Project", space.name, "modified")
		frappe.get_doc("GP Project", space.name).move_to_team(origin.name)
		self.assertEqual(frappe.db.get_value("GP Project", space.name, "modified"), before)
		self.assertEqual(teams(moved), dict.fromkeys(moved, origin.name))

		frappe.get_doc("GP Project", space.name).move_to_team(destination.name)

		self.assertEqual(self.team_of(space), destination.name)
		self.assertEqual(teams(moved), dict.fromkeys(moved, destination.name))
		self.assertEqual(teams(untouched), dict.fromkeys(untouched, origin.name))

	def test_a_space_manager_may_move_it_only_into_a_community_they_can_reach(self):
		"""Every member of a private Space may manage it, so the Space write check alone
		would let them move it anywhere. The move also needs access to the destination."""
		origin = create_community("Access Origin Community", members=[self.member])
		space = create_space(
			"Access Moving Space", origin, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		hidden = create_community(
			"Hidden Destination Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.second_member]
		)
		joined = create_community(
			"Joined Destination Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		public = create_community("Public Destination Community", members=[self.second_member])

		def move(team):
			with self.as_user(self.member):
				frappe.get_doc("GP Project", space.name).move_to_team(team)

		refused = (
			("a private community they are not in", hidden.name, frappe.PermissionError),
			# frappe.db.get_value treats a dict as filters, so an untyped team would match
			# any community the filters describe.
			("a non-string team", {"visibility": VISIBILITY_GENERAL}, frappe.FrappeTypeError),
		)
		for case, team, error in refused:
			with self.subTest(refused=case):
				with self.assertRaises(error):
					move(team)
				self.assertEqual(self.team_of(space), origin.name)

		allowed = (
			("a private community they are in", joined.name),
			("a public community", public.name),
			("uncategorized", None),
		)
		for case, team in allowed:
			with self.subTest(allowed=case):
				move(team)
				self.assertEqual(self.team_of(space), team)


class TestSpaceMembership(GameplanTestCase):
	"""Joining a public space needs only visibility. Every managing action (adding and
	removing members, inviting guests) needs manage access: space membership for a
	private space, community admin for a public one."""

	def test_joining_and_leaving_are_idempotent_one_at_a_time_and_in_bulk(self):
		community = create_community("Joinable Community", members=[self.member])
		space = create_space("Joinable Space", community)
		first = create_space("Bulk Membership Space One", community)
		second = create_space("Bulk Membership Space Two", community)

		with self.as_user(self.member):
			frappe.get_doc("GP Project", space.name).join()
			frappe.get_doc("GP Project", space.name).join()
		self.assertEqual(space_members(space), [self.member.name])

		with self.as_user(self.member):
			frappe.get_doc("GP Project", space.name).leave()
			frappe.get_doc("GP Project", space.name).leave()
		self.assertEqual(space_members(space), [])

		# The sidebar's multi-select editor sends the selection as-is: list API names are
		# ints, and an empty selection must be a no-op rather than an iteration over None.
		with self.as_user(self.member):
			self.assertIsNone(join_spaces())
			self.assertIsNone(join_spaces(spaces=[]))
		self.assertFalse(is_space_member(first, self.member) or is_space_member(second, self.member))

		with self.as_user(self.member):
			join_spaces(spaces=[int(first.name), int(second.name)])
		self.assertTrue(is_space_member(first, self.member) and is_space_member(second, self.member))

		with self.as_user(self.member):
			self.assertIsNone(leave_spaces())
			self.assertIsNone(leave_spaces(spaces=[]))
		self.assertTrue(is_space_member(first, self.member) and is_space_member(second, self.member))

		with self.as_user(self.member):
			leave_spaces(spaces=[int(first.name), int(second.name)])
		self.assertFalse(is_space_member(first, self.member) or is_space_member(second, self.member))

		hidden = create_community(
			"Blocked Join Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		unreachable = create_space("Blocked Join Space", hidden)
		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			unreachable.join()
		self.assertFalse(is_space_member(unreachable, self.second_member))

	def test_managing_members_and_inviting_guests_needs_manage_access(self):
		community = create_community("Managed Community", members=[self.member, self.second_member])
		private = create_space(
			"Managed Private Space", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		public = create_space("Managed Public Space", community)

		# GP Invitation.after_insert emails the invitee. Muting it keeps the test off the
		# site's outgoing Email Account, as InvitationTestCase in test_invitations.py does.
		with patch("frappe.sendmail"):
			denied = (
				(
					"a non-member adding to a private space",
					self.second_member,
					private.add_member,
					self.outsider.name,
				),
				(
					"a non-member inviting to a private space",
					self.second_member,
					private.invite_guest,
					"blocked_private_guest@example.com",
				),
				(
					"a regular member inviting to a public space",
					self.member,
					public.invite_guest,
					"blocked_public_guest@example.com",
				),
			)
			for case, user, action, argument in denied:
				with self.subTest(denied=case):
					with self.as_user(user), self.assertRaises(frappe.PermissionError):
						action(argument)
			self.assertFalse(is_space_member(private, self.outsider))
			self.assertFalse(
				frappe.db.exists("GP Invitation", {"email": ("like", "blocked_%_guest@example.com")})
			)

			with self.as_user(self.member):
				frappe.get_doc("GP Project", private.name).add_member(self.second_member.name)
				frappe.get_doc("GP Project", private.name).add_member(self.outsider.name)
				frappe.get_doc("GP Project", private.name).invite_guest("new_perm_guest@example.com")

		invitation = frappe.db.get_value(
			"GP Invitation", {"email": "new_perm_guest@example.com"}, ["role", "projects"], as_dict=True
		)
		self.assertEqual(invitation.role, "Gameplan Guest")
		self.assertEqual(frappe.parse_json(invitation.projects), [private.name])

		with self.as_user(self.member):
			frappe.get_doc("GP Project", private.name).remove_member(self.second_member.name)

		self.assertEqual(sorted(space_members(private)), sorted([self.member.name, self.outsider.name]))

	def test_joined_spaces_are_member_rows_and_guest_grants_as_strings_without_repeats(self):
		"""`get_joined_spaces` is the sidebar's source of truth for "my spaces"."""
		community = create_community("Joined Spaces Community", members=[self.member, self.second_member])
		joined = create_space("Joined Space", community, members=[self.member])
		create_space("Someone Elses Space", community, members=[self.second_member])
		granted = create_space("Guest Granted Space", community)
		both = create_space("Guest And Member Space", community, members=[self.guest])
		grant_guest_access(self.guest, granted)
		grant_guest_access(self.guest, both)

		with self.as_user(self.member):
			# The SPA types the endpoint `string[]` and matches with `includes()`, so an
			# integer name would silently never match.
			self.assertEqual(get_joined_spaces(), [str(joined.name)])

		with self.as_user(self.guest):
			# An exact list, not a set: the two source queries pluck the same space from
			# differently typed columns (GP Project.name is an integer, GP Guest
			# Access.project a string), and a set of mixed types cannot dedupe them.
			self.assertEqual(get_joined_spaces(), [str(both.name), str(granted.name)])


class TestSpaceReadState(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("Read State Community", members=[self.member, self.second_member])
		self.space = create_space(
			"Read State Space", self.community, members=[self.member, self.second_member]
		)
		with self.as_user(self.second_member):
			self.discussion = create_discussion("Unread Space Discussion", self.space)

	def is_unread(self, user):
		return frappe.db.get_value(
			"GP Unread Record", {"user": user.name, "discussion": self.discussion.name}, "is_unread"
		)

	def test_marking_a_space_read_clears_only_the_readers_unread_state(self):
		with self.as_user(self.member):
			frappe.get_doc("GP Project", self.space.name).mark_all_as_read()

		self.assertEqual(self.is_unread(self.member), 0)
		self.assertEqual(self.is_unread(self.outsider), 1)
		visit = visit_of(self.space, self.member)
		self.assertTrue(visit.last_visit and visit.mark_all_read_at)

		# Marking again, in bulk with the int names the list API returns, updates the
		# existing visit rather than adding a second.
		frappe.db.set_value(
			"GP Project Visit",
			{"user": self.member.name, "project": self.space.name},
			{"last_visit": OLD_TIMESTAMP, "mark_all_read_at": OLD_TIMESTAMP},
		)
		frappe.db.set_value(
			"GP Unread Record", {"user": self.member.name, "discussion": self.discussion.name}, "is_unread", 1
		)
		with self.as_user(self.member):
			mark_all_as_read(spaces=[int(self.space.name)])

		self.assertEqual(self.is_unread(self.member), 0)
		self.assertEqual(visit_count(self.space, self.member), 1)
		visit = visit_of(self.space, self.member)
		self.assertTrue(is_later(visit.last_visit, OLD_TIMESTAMP))
		self.assertTrue(is_later(visit.mark_all_read_at, OLD_TIMESTAMP))

	def test_visiting_keeps_one_row_per_user_and_space(self):
		"""`track_visit` is a get-then-insert. One row per (user, Space) is what the unread
		badge rests on: with two, a discussion matches both read-tracking predicates on
		different joined rows and the count doubles (see TestSpaceUnreadCounts)."""
		frappe.get_doc(
			doctype="GP Project Visit",
			user=self.member.name,
			project=self.space.name,
			last_visit=OLD_TIMESTAMP,
		).insert(ignore_permissions=True)
		other = create_space("Second Visit Space", self.community, members=[self.member])

		with self.as_user(self.member):
			frappe.get_doc("GP Project", self.space.name).track_visit()
			frappe.get_doc("GP Project", self.space.name).track_visit()
			track_visits(spaces=[int(self.space.name), int(other.name)])

		self.assertEqual(visit_count(self.space, self.member), 1)
		visit = visit_of(self.space, self.member)
		self.assertTrue(is_later(visit.last_visit, OLD_TIMESTAMP))
		self.assertIsNone(visit.mark_all_read_at)
		self.assertEqual(visit_count(other, self.member), 1)

	def _another_tab_inserts_the_visit_after_the_check(self):
		get_value = frappe.db.get_value
		visit_filters = {"user": self.member.name, "project": str(self.space.name)}

		def get_value_then_insert(doctype, *args, **kwargs):
			result = get_value(doctype, *args, **kwargs)
			if doctype == "GP Project Visit" and not result:
				frappe.get_doc(
					doctype="GP Project Visit", last_visit=frappe.utils.now(), **visit_filters
				).insert(ignore_permissions=True)
			return result

		return patch.object(frappe.db, "get_value", side_effect=get_value_then_insert)

	def test_a_first_space_visit_from_two_tabs_at_once_does_not_fail(self):
		with self.as_user(self.member):
			space = frappe.get_doc("GP Project", self.space.name)
			with self._another_tab_inserts_the_visit_after_the_check(), duplicate_inserts_raise():
				space.track_visit()

		self.assertEqual(visit_count(self.space, self.member), 1)
		self.assertEqual(frappe.message_log, [])

	def test_marking_a_space_read_while_another_tab_records_the_first_visit_keeps_the_mark(self):
		with self.as_user(self.member):
			space = frappe.get_doc("GP Project", self.space.name)
			with self._another_tab_inserts_the_visit_after_the_check(), duplicate_inserts_raise():
				space.mark_all_as_read()

		self.assertEqual(visit_count(self.space, self.member), 1)
		self.assertIsNotNone(visit_of(self.space, self.member).mark_all_read_at)
		self.assertEqual(frappe.message_log, [])

	def test_a_first_space_visit_records_the_community(self):
		with self.as_user(self.member):
			frappe.get_doc("GP Project", self.space.name).track_visit()

		self.assertEqual(visit_of(self.space, self.member, ["team"]).team, self.space.team)

	def test_visits_and_mark_read_need_view_access(self):
		"""A guest reaches a Space only through a GP Guest Access grant, and that grant is
		the only thing `require_view_access` accepts from them. Both branches of
		`track_visit` save with `ignore_permissions=True`, so that check is all that
		stands between a user and someone else's Space."""
		hidden_community = create_community(
			"Private Visit Community", visibility=VISIBILITY_MEMBER_ACCESS, members=[self.member]
		)
		hidden = create_space(
			"Private Visit Space",
			hidden_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)

		refused = (
			("guest without a grant visits", self.guest, self.space, "track_visit"),
			("outsider visits a private space", self.outsider, hidden, "track_visit"),
			("outsider marks a private space read", self.outsider, hidden, "mark_all_as_read"),
		)
		for case, user, space, method in refused:
			with self.subTest(refused=case):
				with self.as_user(user), self.assertRaises(frappe.PermissionError):
					getattr(frappe.get_doc("GP Project", space.name), method)()
				self.assertEqual(visit_count(space, user), 0)

		grant_guest_access(self.guest, self.space)
		with self.as_user(self.guest):
			space = frappe.get_doc("GP Project", self.space.name)
			space.track_visit()
			space.track_visit()
			space.mark_all_as_read()

		# Counted because `mark_all_read_at` alone reads the same whether the stamp landed
		# on the existing visit or on a second one.
		self.assertEqual(visit_count(self.space, self.guest), 1)
		visit = visit_of(self.space, self.guest)
		self.assertTrue(visit.last_visit and visit.mark_all_read_at)


class TestSpaceUnreadCounts(GameplanTestCase):
	"""`get_unread_count` drives the unread badge next to every space.

	Two read-tracking regimes feed one number. A space the user has marked read counts
	every discussion posted after that space-level timestamp; a space never marked read
	falls back to per-discussion visits. A space is counted under exactly one regime,
	and both must ignore other users' rows.
	"""

	MARKED_READ_AT = "2026-01-02 00:00:00"

	def setUp(self):
		super().setUp()
		self.community = create_community("Unread Count Community", members=[self.member, self.second_member])

	def space(self, title):
		return create_space(title, self.community, members=[self.member, self.second_member])

	def discussion(self, title, space, last_post_at):
		discussion = create_discussion(title, space)
		frappe.db.set_value(
			"GP Discussion", discussion.name, "last_post_at", last_post_at, update_modified=False
		)
		return discussion

	def visit_space(self, space, user, last_visit, mark_all_read_at=None):
		frappe.get_doc(
			doctype="GP Project Visit",
			user=user.name,
			project=space.name,
			last_visit=last_visit,
			mark_all_read_at=mark_all_read_at,
		).insert(ignore_permissions=True)

	def visit_discussion(self, discussion, user, last_visit):
		frappe.get_doc(
			doctype="GP Discussion Visit", user=user.name, discussion=discussion.name, last_visit=last_visit
		).insert(ignore_permissions=True)

	def counts(self, user=None):
		"""Counts keyed by space name as a string. Keys arrive as whatever the Link column
		stores (int on MariaDB, str on SQLite)."""
		with self.as_user(user or self.member):
			return {str(space): int(count) for space, count in get_unread_count().items()}

	def test_unread_counts_cover_every_read_tracking_regime_at_once(self):
		"""One assertion over every space, because the interesting failures are spaces that
		should be absent (fully read) or counted under the wrong regime, which a
		per-space assertion would not notice."""
		self.assertEqual(self.counts(self.outsider), {})

		marked_read = self.space("Marked Read Space")
		self.discussion("Read Before Mark", marked_read, "2026-01-01 09:00:00")
		self.discussion("Posted After Mark", marked_read, "2026-01-03 09:00:00")
		self.discussion("Posted Later Still", marked_read, "2026-01-04 09:00:00")
		self.visit_space(marked_read, self.member, self.MARKED_READ_AT, self.MARKED_READ_AT)

		fully_read = self.space("Fully Read Space")
		self.discussion("Everything Read", fully_read, "2026-01-01 09:00:00")
		self.visit_space(fully_read, self.member, self.MARKED_READ_AT, self.MARKED_READ_AT)

		never_visited = self.space("Never Visited Space")
		self.discussion("Unseen One", never_visited, "2026-01-01 09:00:00")
		self.discussion("Unseen Two", never_visited, "2026-01-05 09:00:00")

		visited_not_marked = self.space("Visited Not Marked Space")
		seen = self.discussion("Seen Discussion", visited_not_marked, "2026-01-01 09:00:00")
		unseen = self.discussion("Unseen Since Visit", visited_not_marked, "2026-01-06 09:00:00")
		self.visit_space(visited_not_marked, self.member, self.MARKED_READ_AT)
		self.visit_discussion(seen, self.member, self.MARKED_READ_AT)
		self.visit_discussion(unseen, self.member, self.MARKED_READ_AT)

		# "Mark all read" covers everything up to and including now. `mark_all_as_read`
		# and a new post stamp off the same clock, so they land on the same second when a
		# post arrives as the user marks the Space read. A `>=` boundary would leave a
		# badge the user could never clear.
		marked_at_post = self.space("Mark Read Boundary Space")
		self.discussion("Posted At The Mark", marked_at_post, self.MARKED_READ_AT)
		self.visit_space(marked_at_post, self.member, self.MARKED_READ_AT, self.MARKED_READ_AT)

		# The same boundary on the per-discussion regime: a visit equal to `last_post_at`
		# means the reader saw the newest post.
		visited_at_post = self.space("Visit Boundary Space")
		read_at_post = self.discussion("Read At The Post", visited_at_post, "2026-01-03 09:00:00")
		self.visit_discussion(read_at_post, self.member, "2026-01-03 09:00:00")

		self.space("Empty Space")

		# Another member has read everything everywhere. None of it may leak into the
		# member's counts: every join in the query is scoped to the session user.
		for space in (marked_read, fully_read, never_visited, visited_not_marked):
			self.visit_space(space, self.second_member, "2026-01-09 00:00:00", "2026-01-09 00:00:00")
		for discussion in (seen, unseen):
			self.visit_discussion(discussion, self.second_member, "2026-01-09 00:00:00")

		self.assertEqual(
			self.counts(),
			{str(marked_read.name): 2, str(never_visited.name): 2, str(visited_not_marked.name): 1},
		)

	def test_a_space_cannot_hold_two_visit_rows_for_one_user(self):
		space = self.space("Duplicate Visit Space")
		self.visit_space(space, self.member, self.MARKED_READ_AT, self.MARKED_READ_AT)

		with self.assertRaises(frappe.UniqueValidationError):
			self.visit_space(space, self.member, self.MARKED_READ_AT)

	def test_unread_counts_are_limited_to_the_users_own_spaces(self):
		"""The joined-space list once gated only the early return, not the counting query,
		so anyone in one space got unread counts for every space on the site, including
		private ones they cannot open."""
		mine = self.space("Own Unread Space")
		self.discussion("Own Unread Discussion", mine, "2026-01-03 09:00:00")

		foreign_community = create_community("Foreign Unread Community", members=[self.outsider])
		theirs = create_space(
			"Foreign Unread Space",
			foreign_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.outsider],
		)
		self.discussion("Foreign Unread Discussion", theirs, "2026-01-03 09:00:00")

		self.assertEqual(self.counts(), {str(mine.name): 1})


class TestSpaceMerge(GameplanTestCase):
	"""Merging renames a space onto another and deletes the original. It is destructive
	and irreversible, so the no-op guards and the permission gate on both spaces carry as
	much weight as the merge itself."""

	def assert_untouched(self, source_name, discussion):
		self.assertTrue(frappe.db.exists("GP Project", source_name))
		self.assertEqual(
			str(frappe.db.get_value("GP Discussion", discussion.name, "project")), str(source_name)
		)

	def assert_merged(self, source_name, target, discussion):
		self.assertFalse(frappe.db.exists("GP Project", source_name))
		self.assertEqual(
			str(frappe.db.get_value("GP Discussion", discussion.name, "project")), str(target.name)
		)

	def test_merging_moves_content_only_when_given_another_real_space(self):
		community = create_community("Merge Community", members=[self.member])
		source = create_space("Merge Source Space", community)
		target = create_space("Merge Target Space", community)
		discussion = create_discussion("Merged Discussion", source)

		# GP Project autoincrements, so `name` is an int, while MergeSpaceDialog sends the
		# combobox value as a string. A guard that compares before coercing sees
		# `"7" != 7`, falls through, and the rename deletes the space and orphans every
		# discussion in it.
		for no_target in (None, str(source.name), int(source.name)):
			with self.subTest(target=no_target):
				frappe.get_doc("GP Project", source.name).merge_with_project(no_target)
				self.assert_untouched(source.name, discussion)

		with self.assertRaisesRegex(frappe.ValidationError, "Invalid Project"):
			frappe.get_doc("GP Project", source.name).merge_with_project(9999999)
		self.assert_untouched(source.name, discussion)

		with patch.object(GPProject, "rename", side_effect=AssertionError("Use the server-only rename path")):
			frappe.get_doc("GP Project", source.name).merge_with_project(target.name)

		self.assert_merged(source.name, target, discussion)

	def test_merging_keeps_one_visit_for_someone_who_visited_both_spaces(self):
		community = create_community("Merge Visits Community", members=[self.member, self.second_member])
		source = create_space("Visited Merge Source", community)
		target = create_space("Visited Merge Target", community)
		earlier, later = OLD_TIMESTAMP, "2026-01-05 00:00:00"
		for space, user, last_visit, mark_all_read_at in (
			(source, self.member, later, later),
			(target, self.member, earlier, earlier),
			(source, self.second_member, later, later),
			(target, self.second_member, later, earlier),
			(source, self.admin, earlier, earlier),
		):
			frappe.get_doc(
				doctype="GP Project Visit",
				user=user.name,
				project=space.name,
				last_visit=last_visit,
				mark_all_read_at=mark_all_read_at,
			).insert(ignore_permissions=True)

		frappe.get_doc("GP Project", source.name).merge_with_project(target.name)

		for user, last_visit, mark_all_read_at in (
			(self.member, later, earlier),
			(self.second_member, later, earlier),
			(self.admin, earlier, earlier),
		):
			with self.subTest(user=user.name):
				self.assertEqual(visit_count(source, user), 0)
				self.assertEqual(visit_count(target, user), 1)
				visit = visit_of(target, user)
				self.assertEqual(str(visit.last_visit), last_visit)
				self.assertEqual(str(visit.mark_all_read_at), mark_all_read_at)

	def test_merging_needs_manage_access_on_both_spaces(self):
		community = create_community("Merge Gate Community", members=[self.member, self.second_member])

		def private_space(title, members):
			return create_space(title, community, visibility=VISIBILITY_MEMBER_ACCESS, members=members)

		mine = private_space("Managed Merge Source", [self.member])
		also_mine = private_space("Managed Merge Target", [self.member])
		theirs = private_space("Unmanaged Merge Space", [self.second_member])
		guest_source = private_space("Guest Merge Source", [self.guest])
		guest_target = private_space("Guest Merge Target", [self.guest])
		discussions = {
			space.name: create_discussion(f"{space.title} Discussion", space)
			for space in (mine, theirs, guest_source)
		}

		refused = (
			# The merge moves every discussion, task and page into the target, so managing
			# the source alone must not let a user push content into a space they don't own.
			("manages only the source", self.member, mine, theirs.name),
			("manages only the target", self.member, theirs, mine.name),
			# An unknown target is refused the same way as a forbidden one. Otherwise
			# "Invalid Project" versus a permission error tells any space manager which
			# GP Project ids exist, private ones included.
			("names an unknown target", self.member, mine, 9999999),
			# A guest with a member row passes can_manage_space, but guest access is read
			# and participate, and merging destroys a space.
			("is a guest with member rows on both", self.guest, guest_source, guest_target.name),
		)
		for case, user, source, target in refused:
			with self.subTest(refused=case):
				with self.as_user(user), self.assertRaises(frappe.PermissionError):
					frappe.get_doc("GP Project", source.name).merge_with_project(target)
				self.assert_untouched(source.name, discussions[source.name])

		with self.as_user(self.member):
			frappe.get_doc("GP Project", mine.name).merge_with_project(also_mine.name)

		self.assert_merged(mine.name, also_mine, discussions[mine.name])
