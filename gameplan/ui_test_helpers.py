# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Cypress seed API for Gameplan E2E tests.

This is the only seed surface for Cypress. It is intentionally NOT named test_* so that
backend test discovery ignores it, and every entry point goes through the layered
`whitelist` gate below.

`reset(scenario=None)` wipes all Gameplan data, forces the four persona users into a known
state, then optionally builds a named scenario and returns its ids dict.
"""

from contextlib import contextmanager
from functools import wraps

import frappe
from frappe.query_builder import Table
from frappe.tests.utils import whitelist_for_tests
from frappe.utils import cint, get_user_by_email

from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
)

# Roles this seed API may mint an invitation for. `gameplan.api.accept_invitation` is
# `allow_guest`, GET-reachable, and hands the invitation's role straight to
# `user.append_roles`, so an unrestricted `role` here would be a privilege-escalation
# primitive: mint yourself a "Gameplan Admin" invitation, then open the link.
INVITABLE_ROLES = ("Gameplan Member", "Gameplan Guest")

PERSONAS = [
	("member@example.com", "Member", "Gameplan Member"),
	("member2@example.com", "Second Member", "Gameplan Member"),
	("gameplan-guest@example.com", "Guest", "Gameplan Guest"),
	("outsider@example.com", "Outsider", "Gameplan Member"),
]

MEMBER = "member@example.com"
SECOND_MEMBER = "member2@example.com"
GUEST = "gameplan-guest@example.com"


def whitelist(fn):
	"""POST-only whitelist for the Cypress seed API, behind three independent gates.

	These endpoints delete every Gameplan row and every framework `User` bar the
	personas, so one truthy config key is not a boundary worth having. Bench installs an
	app by putting its repo directory on `sys.path`, so this file is present on every
	production server and packaging cannot exclude it — the gating has to be at runtime.

	Gate 1 is frappe's own `whitelist_for_tests`, which refuses unless the process is a
	test run, a dev server (`bench start`, or `DEV_SERVER=1 bench serve`) with
	`allow_tests` in the site config, or CI. A production server is none of those, which
	makes this module dead there whatever `site_config.json` says.

	Gate 2 is `enable_ui_tests`, read through `cint` so a *string* like "0" or "false" in
	`site_config.json` reads as disabled rather than as a truthy string.

	Gate 3 is System Manager. Cypress drives every one of these as Administrator, whom
	`frappe.only_for` waves through, so the check only costs a logged-in non-admin — which
	is exactly who should not be able to wipe the site.
	"""

	@wraps(fn)
	def guarded(*args, **kwargs):
		if not cint(frappe.conf.enable_ui_tests):
			frappe.throw(
				"Cannot run UI tests. Set 'enable_ui_tests' to 1 in site_config.json to continue. "
				'The value is read with cint, so the quoted strings "true"/"false"/"0" all read '
				"as disabled — use a number or a JSON boolean."
			)
		frappe.only_for("System Manager", message=True)
		return fn(*args, **kwargs)

	return whitelist_for_tests(methods=["POST"])(guarded)


@whitelist
def reset(scenario: str | None = None):
	"""Wipe Gameplan data, reset personas, optionally build a scenario.

	Returns the scenario's ids, and `users`: each persona's User ID by email. New users get
	a random ID on Frappe v17, so a spec cannot assume that the two are the same.
	"""
	if scenario and scenario not in SCENARIOS:
		valid = ", ".join(sorted(SCENARIOS))
		frappe.throw(f"Unknown scenario '{scenario}'. Valid scenarios: {valid}")

	_delete_gameplan_data()
	_reset_personas()

	ids = SCENARIOS[scenario]() if scenario else {}
	return {**ids, "users": {email: get_user_by_email(email) for email, _, _ in PERSONAS}}


def _delete_gameplan_data():
	for doctype in frappe.get_all("DocType", filters={"module": "Gameplan"}, fields=["name", "issingle"]):
		# A single doctype has no table of its own; its values live in Singles.
		if doctype.issingle:
			frappe.db.delete("Singles", {"doctype": doctype.name})
		else:
			frappe.db.delete(doctype.name)

	administrator = frappe.get_doc("User", "Administrator")
	gameplan_roles = [role for role in administrator.roles if role.role.startswith("Gameplan ")]
	# Saving a User is slow and `reset` runs before nearly every spec, so skip the save when a
	# previous reset already left Administrator with exactly this role.
	if [role.role for role in gameplan_roles] == ["Gameplan Admin"]:
		return
	for role in gameplan_roles:
		administrator.remove(role)
	administrator.append_roles("Gameplan Admin")
	administrator.save(ignore_permissions=True)


def _reset_personas():
	persona_users = [user for email, _, _ in PERSONAS if (user := get_user_by_email(email))]
	keep_users = ["Administrator", "Guest", *persona_users]
	for user in frappe.get_all("User", filters={"name": ["not in", keep_users]}):
		frappe.delete_doc("User", user.name)

	for email, first_name, role in PERSONAS:
		if name := get_user_by_email(email):
			user = frappe.get_doc("User", name)
			user.first_name = first_name
			user.middle_name = None
			user.last_name = None
		else:
			user = frappe.get_doc(
				doctype="User",
				email=email,
				first_name=first_name,
				send_welcome_email=0,
			)
		user.enabled = 1
		# Hashing a password is deliberately slow, and no spec changes a persona's password,
		# so only a persona without one gets it.
		if not name or not _has_password(name):
			user.new_password = "admin"
			# Personas share a trivial password; the site's password policy would reject it.
			user.flags.ignore_password_policy = True
		# A previous spec may change roles. Each persona must regain only its test role.
		user.set("roles", [])
		user.append_roles(role)
		user.save(ignore_permissions=True)


def _has_password(user):
	auth = Table("__Auth")
	return bool(
		frappe.qb.from_(auth)
		.select(auth.name)
		.where((auth.doctype == "User") & (auth.name == user) & (auth.fieldname == "password"))
		.limit(1)
		.run()
	)


# -- scenario builders -------------------------------------------------------


@contextmanager
def _as_user(user):
	"""Run a block as `user` so documents get the right owner at insert time.

	Owner matters beyond the `owner` column: GP Discussion's `after_insert` creates an
	unread record for every space member *except* the owner. Inserting as Administrator
	and rewriting `owner` afterwards would leave the seeded owner holding an unread
	record for their own post — a state the product can never produce.
	"""
	original_user = frappe.session.user
	original_sid = frappe.session.sid
	original_data = frappe.session.data
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(original_user)
		# frappe.set_user() also overwrites session.sid (with the username) and clears
		# session.data. Left that way, the caller's real session no longer resolves and
		# every request after this one in the same Cypress session falls back to Guest.
		frappe.session.sid = original_sid
		frappe.session.data = original_data


def _create_community(title, *, visibility=VISIBILITY_GENERAL):
	"""Community that always includes member + member2 so their sidebars resolve."""
	community = frappe.get_doc(doctype="GP Team", title=title, visibility=visibility)
	for email in (MEMBER, SECOND_MEMBER):
		community.append("members", {"user": get_user_by_email(email)})
	community.insert(ignore_permissions=True)
	return community


def _general_space(community):
	return frappe.db.get_value("GP Project", {"team": community.name, "title": "General"}, "name")


def _create_space(title, community, *, visibility=VISIBILITY_GENERAL, members=()):
	space = frappe.get_doc(doctype="GP Project", title=title, team=community.name, visibility=visibility)
	space.insert(ignore_permissions=True)
	for email in members:
		space.append("members", {"user": get_user_by_email(email)})
	space.save(ignore_permissions=True)
	return space


def _create_discussion(title, space, *, content="Seed content", owner=MEMBER):
	with _as_user(get_user_by_email(owner)):
		return frappe.get_doc(doctype="GP Discussion", title=title, project=space, content=content).insert(
			ignore_permissions=True
		)


def _create_page(title, space, *, content="Seed content", owner=MEMBER):
	with _as_user(get_user_by_email(owner)):
		return frappe.get_doc(doctype="GP Page", title=title, project=space, content=content).insert(
			ignore_permissions=True
		)


def _onboarded():
	community = _create_community("Acme")
	return {"community": community.name, "space": _general_space(community)}


def _space_with_discussion():
	community = _create_community("Acme")
	space = _create_space("Engineering", community)
	discussion = _create_discussion("Welcome thread", space.name)
	return {
		"community": community.name,
		"space": space.name,
		# The empty auto-created General space: a second space to move content into, and
		# the one place a spec can assert an empty state.
		"general_space": _general_space(community),
		"discussion": discussion.name,
		"discussion_slug": discussion.slug,
	}


def _private_space_with_guest():
	community = _create_community("Acme")
	general = _general_space(community)
	private_space = _create_space(
		"Secret Plans", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[MEMBER]
	)
	frappe.get_doc(
		doctype="GP Guest Access", user=get_user_by_email(GUEST), project=private_space.name
	).insert(ignore_permissions=True)
	# Both discussions share the word "roadmap" so a single search separates who may see
	# what: member is in the private space, member2 is only in the community.
	public_discussion = _create_discussion(
		"Public roadmap", general, content="Roadmap notes everyone in the community can read."
	)
	discussion = _create_discussion(
		"Secret thread", private_space.name, content="Roadmap notes only the space members can read."
	)
	return {
		"community": community.name,
		"space": general,
		"private_space": private_space.name,
		"discussion": discussion.name,
		"public_discussion": public_discussion.name,
	}


def _unread_discussion():
	"""One community, two spaces, and a post the member has not read.

	The unread record is not seeded: GP Discussion's `after_insert` creates one for every
	space member except the owner, so a post written by member2 is genuinely unread for
	member.
	"""
	community = _create_community("Acme")
	general = _general_space(community)
	second_space = _create_space("Product", community)
	discussion = _create_discussion(
		"Unread thread", general, content="Something to catch up on.", owner=SECOND_MEMBER
	)
	return {
		"community": community.name,
		"space": general,
		"second_space": second_space.name,
		"discussion": discussion.name,
	}


def _two_communities():
	alpha = _create_community("Alpha")
	beta = _create_community("Beta")
	alpha_space = _create_space("Alpha Space", alpha)
	beta_space = _create_space("Beta Space", beta)
	return {
		"communities": [alpha.name, beta.name],
		"spaces": [alpha_space.name, beta_space.name],
	}


def _search_page():
	acme = _create_community("Acme")
	general = _general_space(acme)
	engineering = _create_space("Engineering", acme)
	beta = _create_community("Beta")
	beta_space = _create_space("Beta Space", beta)

	launch_tag = '<span class="tag-item" data-tag-label="launch">#launch</span>'
	target = _create_discussion(
		"Launch roadmap",
		engineering.name,
		content=f"<p>The launch roadmap is ready.</p>{launch_tag}",
	)
	_create_discussion(
		"Design roadmap",
		engineering.name,
		content=f"<p>A roadmap written by another author.</p>{launch_tag}",
		owner=SECOND_MEMBER,
	)
	_create_discussion(
		"Beta roadmap",
		beta_space.name,
		content=f"<p>A roadmap in another community.</p>{launch_tag}",
	)
	_create_discussion(
		"General roadmap",
		general,
		content=f"<p>A roadmap in another space.</p>{launch_tag}",
	)
	_create_page("Engineering roadmap page", engineering.name)
	_create_discussion(
		"Untagged roadmap",
		engineering.name,
		content='<p>A roadmap with a different tag.</p><span class="tag-item" '
		'data-tag-label="planning">#planning</span>',
	)

	return {
		"community": acme.name,
		"space": engineering.name,
		"discussion": target.name,
	}


def _public_space():
	"""General community with one Public space (Announcements) plus General and Member Access spaces."""
	member, second_member = get_user_by_email(MEMBER), get_user_by_email(SECOND_MEMBER)
	community = frappe.get_doc(
		doctype="GP Team",
		title="Open Source",
		visibility=VISIBILITY_GENERAL,
		members=[{"user": member, "is_admin": 1}, {"user": second_member}],
	).insert(ignore_permissions=True)
	general = _general_space(community)
	public_space = _create_space("Announcements", community, visibility=VISIBILITY_PUBLIC)
	private_space = _create_space(
		"Core Team", community, visibility=VISIBILITY_MEMBER_ACCESS, members=[MEMBER]
	)
	mention = (
		f'<span data-type="mention" data-id="{second_member}" data-label="Second Member">'
		"@Second Member</span>"
	)
	discussion = _create_discussion(
		"Welcome to Open Source", public_space.name, content=f"<p>Welcome! Ask {mention} anything.</p>"
	)
	with _as_user(second_member):
		comment = frappe.get_doc(
			doctype="GP Comment",
			reference_doctype="GP Discussion",
			reference_name=discussion.name,
			content="<p>Glad to be here.</p>",
		).insert(ignore_permissions=True)
	with _as_user(member):
		comment.react(operations=[{"emoji": "🎉", "operation": "add"}])
		poll = frappe.get_doc(
			doctype="GP Poll",
			title="Ship it this week?",
			discussion=discussion.name,
			options=[{"title": "Yes"}, {"title": "Not yet"}],
		).insert(ignore_permissions=True)
	with _as_user(second_member):
		frappe.get_doc("GP Poll", poll.name).submit_vote("Yes")
	hidden_discussion = _create_discussion("Members-only thread", general)
	_create_discussion("Core team thread", private_space.name)
	return {
		"community": community.name,
		"space": public_space.name,
		"general_space": general,
		"private_space": private_space.name,
		"discussion": discussion.name,
		"discussion_slug": discussion.slug,
		"hidden_discussion": hidden_discussion.name,
	}


SCENARIOS = {
	"onboarded": _onboarded,
	"space_with_discussion": _space_with_discussion,
	"private_space_with_guest": _private_space_with_guest,
	"search_page": _search_page,
	"two_communities": _two_communities,
	"unread_discussion": _unread_discussion,
	"public_space": _public_space,
}


@whitelist
def rebuild_search_index():
	"""Rebuild the search index, discarding rows from earlier scenarios.

	The rows are cleared in place. `rebuild_index` deletes the index file instead, and a
	background index job that still has the old file open then corrupts the new one.
	"""
	from gameplan.search_sqlite import GameplanSearch

	search = GameplanSearch()
	if search.index_exists():
		search._with_connection(search._clear_rows)
	search.build_index()


@whitelist
def create_invitation(email: str, role: str = "Gameplan Member", projects: list[str | int] | None = None):
	"""Mint a pending GP Invitation and return its key so a spec can drive the
	accept journey (visit /api/method/gameplan.api.accept_invitation?key=...).

	`role` is restricted to `INVITABLE_ROLES`: the accept endpoint is `allow_guest` and
	GET-reachable, so a caller-chosen role would let anyone hand themselves
	"Gameplan Admin" by minting an invitation and opening its link. The specs only ever
	need the two non-privileged roles.

	`invite_via_email` short-circuits when `dev_server` is set, so we toggle it
	to keep the seed from sending (or failing to send) a real email.
	"""
	if role not in INVITABLE_ROLES:
		frappe.throw(
			f"Cannot mint an invitation for role {role!r}. "
			f"This seed endpoint only issues: {', '.join(INVITABLE_ROLES)}."
		)

	previous = getattr(frappe.local, "dev_server", None)
	frappe.local.dev_server = True
	try:
		invitation = frappe.get_doc(
			doctype="GP Invitation",
			email=email,
			role=role,
			projects=frappe.as_json(projects) if projects else None,
		).insert(ignore_permissions=True)
	finally:
		frappe.local.dev_server = previous

	return {"name": invitation.name, "email": invitation.email, "key": invitation.flags.invite_key}
