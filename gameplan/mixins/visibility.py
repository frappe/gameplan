# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import frappe
from frappe import _
from frappe.utils import cint

from gameplan.permissions import get_audience_roles, is_global_admin, users_who_can_view_space
from gameplan.realtime import notify_unread_counts_changed
from gameplan.roles import GAMEPLAN_ROLES
from gameplan.utils.document import with_stored_document
from gameplan.visibility import (
	VISIBILITY_GENERAL,
	VISIBILITY_PUBLIC,
	refresh_anonymous_readable,
	tiers_for,
	visibility_tier,
)

SPACE_STATE_DOCTYPES = ("GP Unread Record", "GP Pinned Project", "GP Followed Project")


class HasVisibility:
	"""Shared visibility validation, audit stamps and access-state updates."""

	def set_default_visibility(self):
		"""Default to General; reject is_private=1 inserts rather than exposing them."""
		if cint(self.get("is_private")):
			frappe.throw(_("is_private is no longer accepted. Set visibility instead."))
		if not self.visibility:
			self.visibility = VISIBILITY_GENERAL

	def check_visibility_change_allowed(self):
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
		before = self.get_doc_before_save()
		if not before or before.visibility == self.visibility:
			return

		lost_access = set()
		for space in self.get_affected_space_names():
			holders = {
				user
				for doctype in SPACE_STATE_DOCTYPES
				for user in frappe.get_all(
					doctype, filters={"project": str(space)}, pluck="user", distinct=True
				)
			}
			lost = holders - set(users_who_can_view_space(holders, space))
			if lost:
				for doctype in SPACE_STATE_DOCTYPES:
					frappe.db.delete(doctype, {"project": str(space), "user": ["in", list(lost)]})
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
		validate_visibility_action(self.doctype, visibility)

		users = gameplan_users()
		spaces = self.get_affected_space_names()
		role_sets = get_audience_roles(users)
		readers_before = {
			space: set(users_who_can_view_space(users, space, role_sets=role_sets)) for space in spaces
		}
		public_before = anonymous_readable_spaces(spaces)
		frappe.db.savepoint("visibility_impact")
		try:
			frappe.db.set_value(self.doctype, self.name, "visibility", visibility, update_modified=False)
			refresh_anonymous_readable(spaces)
			readers_after = {
				space: set(users_who_can_view_space(users, space, role_sets=role_sets)) for space in spaces
			}
			public_after = anonymous_readable_spaces(spaces)
		finally:
			frappe.db.rollback(save_point="visibility_impact")

		gained = {space: readers_after[space] - readers_before[space] for space in spaces}
		lost = {space: readers_before[space] - readers_after[space] for space in spaces}
		losing = set().union(*lost.values())
		_admins, guests = role_sets
		losing_names = (
			sorted(
				name.strip()
				for name in frappe.get_all("User", filters={"name": ["in", list(losing)]}, pluck="full_name")
				if name
			)
			if len(losing) <= 5
			else []
		)

		return {
			"blocked_by": self.get_visibility_blockers(visibility),
			"users_gaining_access": len(set().union(*gained.values())),
			"users_losing_access": len(losing),
			"users_losing_access_names": losing_names,
			"losing_access_are_guests": bool(losing) and losing <= guests,
			"readers_after": len(readers_after[spaces[0]]) if self.doctype == "GP Project" else None,
			"discussions_revealed": count_discussions([space for space in spaces if gained[space]]),
			"spaces_losing_readers": sum(bool(lost[space]) for space in spaces),
			"discussions_made_public": count_discussions(public_after - public_before),
			"discussions_no_longer_public": count_discussions(public_before - public_after),
			"leaving_public": bool(public_before - public_after),
		}


def validate_visibility_action(doctype, visibility):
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
			filters={"name": ["in", [str(space) for space in spaces]], "is_anonymous_readable": 1},
			pluck="name",
		)
	)


def count_discussions(spaces):
	return frappe.db.count("GP Discussion", {"project": ["in", [str(s) for s in spaces]]}) if spaces else 0
