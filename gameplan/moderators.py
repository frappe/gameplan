import frappe
from frappe import _

from gameplan.api import require_admin


def moderator_rows(user):
	return frappe.get_all(
		"GP Member",
		filters={"user": user, "parenttype": "GP Team", "is_moderator": 1},
		pluck="parent",
	)


@frappe.whitelist(methods=["POST"])
def moderators(users: list):
	"""Return which of `users` moderate at least one Community. Admin only."""
	require_admin()
	if not isinstance(users, list) or len(users) > 500:
		frappe.throw(_("Pass a list of at most 500 users"))
	return frappe.get_all(
		"GP Member",
		filters={"user": ["in", users], "parenttype": "GP Team", "is_moderator": 1},
		pluck="user",
		distinct=True,
	)


@frappe.whitelist(methods=["POST"])
def moderator_communities(user: str):
	"""List the active Communities `user` belongs to, and whether they moderate each. Admin only."""
	require_admin()
	Member, Team = frappe.qb.DocType("GP Member"), frappe.qb.DocType("GP Team")
	return (
		frappe.qb.from_(Member)
		.join(Team)
		.on(Team.name == Member.parent)
		.select(Team.name, Team.title, Member.is_moderator)
		.where((Member.parenttype == "GP Team") & (Member.user == user) & Team.archived_at.isnull())
		.orderby(Team.title)
		.run(as_dict=True)
	)


@frappe.whitelist(methods=["POST"])
def set_moderated_communities(user: str, communities: list):
	"""Make `user` a moderator of exactly these Communities, and of no others. Admin only."""
	from gameplan.gameplan.doctype.gp_team.gp_team import set_community_moderator

	require_admin()
	if not isinstance(communities, list) or any(not isinstance(name, str) for name in communities):
		frappe.throw(_("Pass a list of Communities"))
	wanted = set(communities)
	allowed = {row.name for row in moderator_communities(user)}
	if wanted - allowed:
		frappe.throw(_("{0} can only moderate active Communities they belong to").format(user))
	current = set(moderator_rows(user))
	for community in current - wanted:
		set_community_moderator(community, user, 0)
	for community in wanted - current:
		set_community_moderator(community, user, 1)
	return sorted(wanted)
