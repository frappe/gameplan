# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Visibility tiers, public-read eligibility, and shared visibility mixin."""

import frappe
from frappe import _
from frappe.utils import cint

from gameplan.realtime import notify_unread_counts_changed
from gameplan.roles import GAMEPLAN_ROLES
from gameplan.utils.document import with_stored_document

VISIBILITY_PUBLIC = "Public"
VISIBILITY_GENERAL = "General"
VISIBILITY_MEMBER_ACCESS = "Member Access"
SPACE_TIERS = (VISIBILITY_PUBLIC, VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS)
COMMUNITY_TIERS = (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS)
VISIBILITY_TIERS = SPACE_TIERS
SIGNED_IN_TIERS = (VISIBILITY_GENERAL, VISIBILITY_PUBLIC)
SPACE_STATE_DOCTYPES = ("GP Unread Record", "GP Pinned Project", "GP Followed Project")


def tiers_for(doctype) -> tuple[str, ...]:
	return COMMUNITY_TIERS if doctype == "GP Team" else SPACE_TIERS


def can_host_public_spaces(community):
	if not hasattr(community, "get"):
		community = frappe.db.get_value("GP Team", community, ["visibility", "archived_at"], as_dict=True)
	return bool(community and community.visibility == VISIBILITY_GENERAL and not community.archived_at)


def is_anonymous_eligible_space(space):
	if not hasattr(space, "get"):
		space = frappe.db.get_value("GP Project", space, ["visibility", "archived_at", "team"], as_dict=True)
	return bool(
		space
		and space.visibility == VISIBILITY_PUBLIC
		and not space.archived_at
		and space.team
		and can_host_public_spaces(space.team)
	)


def is_anonymous_eligible_community(community):
	name = community if isinstance(community, str) else community.get("name")
	return can_host_public_spaces(community) and bool(
		frappe.db.exists(
			"GP Project", {"team": name, "visibility": VISIBILITY_PUBLIC, "archived_at": ["is", "not set"]}
		)
	)


def is_anonymous_eligible_discussion(discussion):
	if not discussion:
		return False
	project = (
		discussion.project
		if hasattr(discussion, "project")
		else discussion.get("project")
		if hasattr(discussion, "get")
		else frappe.db.get_value("GP Discussion", discussion, "project")
	)
	return is_anonymous_eligible_space(project)


def require_admin_to_publish(was_public, will_be_public):
	from gameplan.permissions import is_global_admin

	if not was_public and will_be_public and not is_global_admin(frappe.session.user):
		frappe.throw(_("Only Gameplan Admins can make existing discussions Public."), frappe.PermissionError)


def visibility_tier(value) -> str:
	"""Fail closed: empty or unknown tiers require Member Access."""
	return value if value in VISIBILITY_TIERS else VISIBILITY_MEMBER_ACCESS


def is_member_access(value) -> bool:
	return visibility_tier(value) == VISIBILITY_MEMBER_ACCESS


def public_team_criterion(Team):
	Project = frappe.qb.DocType("GP Project")
	return Team.name.isin(
		frappe.qb.from_(Project).select(Project.team).where(Project.is_anonymous_readable == 1)
	)


def anonymous_readable_criterion(Project):
	Team = frappe.qb.DocType("GP Team")
	open_teams = (
		frappe.qb.from_(Team)
		.select(Team.name)
		.where((Team.visibility == VISIBILITY_GENERAL) & Team.archived_at.isnull())
	)
	return (
		(Project.visibility == VISIBILITY_PUBLIC)
		& Project.archived_at.isnull()
		& Project.team.isin(open_teams)
	)


def check_public_space_placement(space):
	if space.visibility != VISIBILITY_PUBLIC or not space.team:
		return
	community = frappe.db.get_value("GP Team", space.team, ["title", "visibility"], as_dict=True)
	if community and community.visibility == VISIBILITY_MEMBER_ACCESS:
		frappe.throw(
			_("{0} is Members only, so its Spaces cannot be Public.").format(community.title),
			title=_("Cannot make this Space Public"),
		)


def check_community_can_close(community):
	if community.visibility != VISIBILITY_MEMBER_ACCESS or not community.has_value_changed("visibility"):
		return
	if public := public_spaces_blocking_close(community.name):
		frappe.throw(
			_("Make these Spaces General or Members only first: {0}").format(", ".join(public)),
			title=_("This Community has Public Spaces"),
		)


def public_spaces_blocking_close(community):
	return frappe.get_all(
		"GP Project",
		filters={"team": community, "visibility": VISIBILITY_PUBLIC, "archived_at": ("is", "not set")},
		pluck="title",
		order_by="title asc",
	)


def demote_archived_public_spaces(community):
	"""Demote archived Public Spaces to General when their Community becomes Member Access."""
	if community.visibility != VISIBILITY_MEMBER_ACCESS or not community.has_value_changed("visibility"):
		return
	values = {
		"visibility": VISIBILITY_GENERAL,
		"visibility_set_by": frappe.session.user,
		"visibility_set_at": frappe.utils.now(),
	}
	for name in frappe.get_all(
		"GP Project", filters={"team": community.name, "visibility": VISIBILITY_PUBLIC}, pluck="name"
	):
		frappe.db.set_value("GP Project", name, values, update_modified=False)


def refresh_anonymous_readable(spaces):
	if not (spaces := [str(space) for space in spaces]):
		return
	Project = frappe.qb.DocType("GP Project")
	frappe.qb.update(Project).set(Project.is_anonymous_readable, 0).where(Project.name.isin(spaces)).run()
	frappe.qb.update(Project).set(Project.is_anonymous_readable, 1).where(Project.name.isin(spaces)).where(
		anonymous_readable_criterion(Project)
	).run()


def find_anonymous_readable_drift() -> list[str]:
	Project = frappe.qb.DocType("GP Project")
	should_be = set(
		frappe.qb.from_(Project)
		.select(Project.name)
		.where(anonymous_readable_criterion(Project))
		.run(pluck=True)
	)
	rows = frappe.qb.from_(Project).select(Project.name, Project.is_anonymous_readable).run()
	return sorted(str(name) for name, stored in rows if bool(cint(stored)) != (name in should_be))


class HasVisibility:
	"""Shared visibility validation, audit stamps and access-state updates."""

	def set_default_visibility(self):
		"""Default to General; reject is_private=1 inserts rather than exposing them."""
		if cint(self.get("is_private")):
			frappe.throw(_("is_private is no longer accepted. Set visibility instead."))
		if not self.visibility:
			self.visibility = VISIBILITY_GENERAL

	def check_visibility_change_allowed(self):
		from gameplan.permissions import is_global_admin

		if is_global_admin(frappe.session.user):
			return
		if self.is_new():
			if visibility_tier(self.visibility) == VISIBILITY_PUBLIC:
				frappe.throw(_("Only Gameplan Admins can create a Public Space."), frappe.PermissionError)
		elif self.has_value_changed("visibility"):
			frappe.throw(_("Only Gameplan Admins can change visibility"), frappe.PermissionError)

	def record_visibility_change(self):
		if self.has_value_changed("visibility"):
			self.visibility_set_by = frappe.session.user
			self.visibility_set_at = frappe.utils.now()

	def refresh_anonymous_readable_flags(self):
		refresh_anonymous_readable(self.get_affected_space_names())

	def reconcile_access_after_visibility_change(self):
		"""Drop unread, pin and follow rows for users who lost access to affected spaces."""
		from gameplan.permissions import users_who_can_view_space

		before = self.get_doc_before_save()
		if not before or before.visibility == self.visibility:
			return
		lost_access = set()
		for space in self.get_affected_space_names():
			holders = {
				user
				for dt in SPACE_STATE_DOCTYPES
				for user in frappe.get_all(dt, filters={"project": str(space)}, pluck="user", distinct=True)
			}
			if lost := holders - set(users_who_can_view_space(holders, space)):
				for dt in SPACE_STATE_DOCTYPES:
					frappe.db.delete(dt, {"project": str(space), "user": ["in", list(lost)]})
				lost_access |= lost
		if lost_access:
			notify_unread_counts_changed(list(lost_access))

	def get_affected_space_names(self):
		raise NotImplementedError

	def get_visibility_blockers(self, visibility):
		return []

	@frappe.whitelist(methods=["POST"])
	@with_stored_document
	def set_visibility(self, visibility: str):
		"""Change the tier through the same audited save used by Desk and REST."""
		validate_visibility_action(self.doctype, visibility)
		self.visibility = visibility
		self.save()

	@frappe.whitelist()
	@with_stored_document
	def get_visibility_change_impact(self, visibility: str):
		"""Preview the actual reader rules inside a savepoint, then roll back the change."""
		from gameplan.permissions import get_audience_roles, users_who_can_view_space

		validate_visibility_action(self.doctype, visibility)
		users, spaces = gameplan_users(), self.get_affected_space_names()
		role_sets = get_audience_roles(users)

		def snapshot():
			return (
				{s: set(users_who_can_view_space(users, s, role_sets=role_sets)) for s in spaces},
				anonymous_readable_spaces(spaces),
			)

		readers_before, public_before = snapshot()
		frappe.db.savepoint("visibility_impact")
		try:
			frappe.db.set_value(self.doctype, self.name, "visibility", visibility, update_modified=False)
			refresh_anonymous_readable(spaces)
			readers_after, public_after = snapshot()
		finally:
			frappe.db.rollback(save_point="visibility_impact")

		gained = {s: readers_after[s] - readers_before[s] for s in spaces}
		lost = {s: readers_before[s] - readers_after[s] for s in spaces}
		losing = set().union(*lost.values())
		losing_names = (
			sorted(
				n.strip()
				for n in frappe.get_all("User", filters={"name": ["in", list(losing)]}, pluck="full_name")
				if n
			)
			if len(losing) <= 5
			else []
		)
		return {
			"blocked_by": self.get_visibility_blockers(visibility),
			"users_gaining_access": len(set().union(*gained.values())),
			"users_losing_access": len(losing),
			"users_losing_access_names": losing_names,
			"losing_access_are_guests": bool(losing) and losing <= role_sets[1],
			"readers_after": len(readers_after[spaces[0]]) if self.doctype == "GP Project" else None,
			"discussions_revealed": count_discussions([s for s in spaces if gained[s]]),
			"spaces_losing_readers": sum(bool(lost[s]) for s in spaces),
			"discussions_made_public": count_discussions(public_after - public_before),
			"discussions_no_longer_public": count_discussions(public_before - public_after),
			"leaving_public": bool(public_before - public_after),
		}


def validate_visibility_action(doctype, visibility):
	from gameplan.permissions import is_global_admin

	if not is_global_admin(frappe.session.user):
		frappe.throw(_("Only Gameplan Admins can change visibility"), frappe.PermissionError)
	if visibility not in tiers_for(doctype):
		frappe.throw(_("Unknown visibility: {0}").format(visibility))


def gameplan_users():
	return frappe.get_all(
		"User", filters={"enabled": 1, "roles.role": ["in", GAMEPLAN_ROLES]}, pluck="name", distinct=True
	)


def anonymous_readable_spaces(spaces):
	if not spaces:
		return set()
	return set(
		frappe.get_all(
			"GP Project",
			filters={"name": ["in", [str(s) for s in spaces]], "is_anonymous_readable": 1},
			pluck="name",
		)
	)


def count_discussions(spaces):
	return frappe.db.count("GP Discussion", {"project": ["in", [str(s) for s in spaces]]}) if spaces else 0
