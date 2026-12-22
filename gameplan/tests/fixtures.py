# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Canonical builders for backend tests.

Product language: Community = GP Team, Space = GP Project (see AGENTS.md).
Builders accept either a doc or a name wherever a linked record is expected.
"""

from unittest.mock import patch

import frappe
import frappe.search.sqlite_search
from frappe.model.document import Document

from gameplan.public_access import PUBLIC_ACCESS_CONFIG_KEY
from gameplan.visibility import (
	COMMUNITY_TIERS,
	SPACE_TIERS,
	VISIBILITY_GENERAL,
	VISIBILITY_MEMBER_ACCESS,
	VISIBILITY_PUBLIC,
)


def _name(doc_or_name):
	"""Unwrap a Document to its name; pass any bare identifier straight through.

	Not an `isinstance(str)` check: several Gameplan doctypes (GP Project,
	GP Discussion) autoname to integers, so a valid name is not always a string.
	"""
	return doc_or_name.name if isinstance(doc_or_name, Document) else doc_or_name


def create_user(email, first_name, role=None):
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
	else:
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first_name,
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
	if role and role not in frappe.get_roles(email):
		user.reload().add_roles(role)
	# Reused test users can outlive a rolled-back profile. Avoid the production hook's commit.
	if not frappe.db.exists("GP User Profile", {"user": user.name}):
		frappe.get_doc(doctype="GP User Profile", user=user.name).insert(ignore_permissions=True)
	return user


def create_admin(email="gameplan-admin@example.com", first_name="Admin"):
	return create_user(email, first_name, "Gameplan Admin")


def create_member(email="member@example.com", first_name="Member"):
	return create_user(email, first_name, "Gameplan Member")


def create_guest(email="gameplan-guest@example.com", first_name="Guest"):
	return create_user(email, first_name, "Gameplan Guest")


def create_community(title="Test Community", *, visibility=VISIBILITY_GENERAL, members=(), admins=()):
	doc = frappe.get_doc(doctype="GP Team", title=title, visibility=visibility)
	for user in members:
		doc.append("members", {"user": _name(user)})
	for user in admins:
		doc.append("members", {"user": _name(user), "is_admin": 1})
	return doc.insert(ignore_permissions=True)


def create_space(title, community, *, visibility=VISIBILITY_GENERAL, members=()):
	doc = frappe.get_doc(doctype="GP Project", title=title, team=_name(community), visibility=visibility)
	doc.insert(ignore_permissions=True)
	for user in members:
		doc.append("members", {"user": _name(user)})
	return doc.save(ignore_permissions=True)


def create_visibility_matrix(title, *, community_members=(), space_members=()):
	"""Create every allowed community/space tier pair without assuming their permissions.

	A Public space cannot sit in a Member Access community, so that pair is left out.
	"""
	spaces = {}
	for community_tier in COMMUNITY_TIERS:
		community = create_community(
			f"{title} {community_tier} Community", visibility=community_tier, members=community_members
		)
		for space_tier in SPACE_TIERS:
			if not is_allowed_pair(community_tier, space_tier):
				continue
			spaces[(community_tier, space_tier)] = create_space(
				f"{title} {community_tier}/{space_tier}",
				community,
				visibility=space_tier,
				members=space_members,
			)
	return spaces


def is_allowed_pair(community_tier, space_tier):
	return not (community_tier == VISIBILITY_MEMBER_ACCESS and space_tier == VISIBILITY_PUBLIC)


def public_access(on=True):
	return patch.dict(frappe.conf, {PUBLIC_ACCESS_CONFIG_KEY: int(bool(on))})


def create_discussion(title, space, *, content="Test content", owner=None):
	doc = frappe.get_doc(doctype="GP Discussion", title=title, project=_name(space), content=content)
	doc.insert(ignore_permissions=True)
	if owner:
		set_owner(doc, owner)
	return doc


def create_comment(reference, *, content="Test comment", owner=None):
	"""Comment on `reference`: a GP Discussion or GP Task document, or a discussion name."""
	doc = frappe.get_doc(
		doctype="GP Comment",
		reference_doctype=reference.doctype if isinstance(reference, Document) else "GP Discussion",
		reference_name=_name(reference),
		content=content,
	)
	doc.insert(ignore_permissions=True)
	if owner:
		set_owner(doc, owner)
	return doc


def create_task(title, space=None, *, owner=None):
	doc = frappe.get_doc(doctype="GP Task", title=title, project=space and _name(space))
	doc.insert(ignore_permissions=True)
	if owner:
		set_owner(doc, owner)
	return doc


def create_page(title, space=None, *, content="Test content", owner=None):
	doc = frappe.get_doc(doctype="GP Page", title=title, project=space and _name(space), content=content)
	doc.insert(ignore_permissions=True)
	if owner:
		set_owner(doc, owner)
	return doc


def create_poll(title, discussion, *, options=("Yes", "No"), anonymous=0, multiple_answers=0, owner=None):
	doc = frappe.get_doc(
		doctype="GP Poll",
		title=title,
		discussion=_name(discussion),
		anonymous=anonymous,
		multiple_answers=multiple_answers,
		options=[{"title": option} for option in options],
	)
	doc.insert(ignore_permissions=True)
	if owner:
		set_owner(doc, owner)
	return doc


def grant_guest_access(user, space):
	filters = {"user": _name(user), "project": _name(space)}
	if frappe.db.exists("GP Guest Access", filters):
		return frappe.get_doc("GP Guest Access", filters)
	return frappe.get_doc(doctype="GP Guest Access", **filters).insert(ignore_permissions=True)


def set_owner(doc, user):
	"""Re-own a doc after insert. Inserts always run as the session user, so tests
	that need content owned by a specific persona rewrite the owner directly."""
	frappe.db.set_value(doc.doctype, doc.name, "owner", _name(user), update_modified=False)
	doc.reload()
	return doc


def declared_http_methods(function) -> set[str]:
	"""The HTTP methods a whitelisted function declares, as a set.

	Frappe stores these as a list on version-16 and as a tuple on develop, so an equality
	assertion against a literal passes on one branch and fails on the other. Comparing sets
	keeps the guard tests honest about what they actually mean.
	"""
	declared = frappe.allowed_http_methods_for_whitelisted_func.get(function)
	if declared is None:
		raise AssertionError(f"{function} is not whitelisted")
	return set(declared)


def drain_search_index_queue():
	"""Synchronously process queued index writes when the installed Frappe uses them.

	version-16 indexes documents inside the doc hook and has no queue processor. On
	develop, the hook only enqueues the document for a scheduled job, so tests that
	need a populated search corpus must explicitly cross that eventual-consistency
	boundary.
	"""
	drain = getattr(frappe.search.sqlite_search, "index_docs_in_queue", None)
	if drain:
		drain()


def duplicate_inserts_raise():
	"""Frappe 16 raises on a unique index clash even when told to ignore duplicates."""
	db_insert = Document.db_insert
	return patch.object(
		Document, "db_insert", autospec=True, side_effect=lambda doc, *args, **kwargs: db_insert(doc)
	)
