# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""Visibility tiers and public-read eligibility for Communities and Spaces."""

import frappe
from frappe import _
from frappe.utils import cint

VISIBILITY_PUBLIC = "Public"
VISIBILITY_GENERAL = "General"
VISIBILITY_MEMBER_ACCESS = "Member Access"
SPACE_TIERS = (VISIBILITY_PUBLIC, VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS)
COMMUNITY_TIERS = (VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS)
VISIBILITY_TIERS = SPACE_TIERS
SIGNED_IN_TIERS = (VISIBILITY_GENERAL, VISIBILITY_PUBLIC)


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
	spaces = [str(space) for space in spaces]
	if not spaces:
		return
	Project = frappe.qb.DocType("GP Project")
	frappe.qb.update(Project).set(Project.is_anonymous_readable, 0).where(Project.name.isin(spaces)).run()
	(
		frappe.qb.update(Project)
		.set(Project.is_anonymous_readable, 1)
		.where(Project.name.isin(spaces))
		.where(anonymous_readable_criterion(Project))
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
