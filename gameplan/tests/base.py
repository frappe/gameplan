# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Shared base for all Gameplan tests: personas + permission assertions."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from gameplan.tests.fixtures import _name, create_admin, create_guest, create_member
from gameplan.tests.search_isolation import guard_real_index


def _restore_session_and_rollback():
	frappe.set_user("Administrator")
	frappe.db.rollback()


class GameplanTestCase(IntegrationTestCase):
	"""Base test case wiring up the standard persona cast and permission helpers.

	Personas (created fresh in every test, rolled back after it):
	- admin: Gameplan Admin (global admin)
	- member: Gameplan Member, the owner of test content
	- second_member: another Gameplan Member
	- guest: Gameplan Guest
	- outsider: Gameplan Member outside every community/space
	"""

	def setUp(self):
		# Registered before anything else, so it runs last (cleanups are LIFO) and — unlike
		# tearDown — still runs when setUp itself raises. unittest skips tearDown in that
		# case, which used to leave a half-built persona set sitting in an open transaction
		# until the next class's setUpClass called frappe.db.commit() and made it permanent
		# on the site.
		# Registered first so it runs after the rollback: the rollback restores the database, and
		# this drops answers cached from it (such as "this user is banned"), which a rollback does
		# not undo and which would otherwise decide the next test.
		self.addCleanup(frappe.local.request_cache.clear)
		self.addCleanup(_restore_session_and_rollback)
		frappe.set_user("Administrator")
		# The SQLite search index is a file outside the MariaDB transaction, so a leak
		# into it survives rollback. Guarding here rather than only in the search tests is
		# deliberate: the leak arrives through frappe's update_doc_index doc_event, so any
		# test that saves a discussion, comment, task or page can cause it.
		guard_real_index(self)
		frappe.db.set_single_value(
			"GP Settings", {"min_title_length": 0, "max_title_length": 0, "min_post_length": 0}
		)
		self.admin = create_admin()
		self.member = create_member("member@example.com", "Member")
		self.second_member = create_member("member2@example.com", "Second Member")
		self.guest = create_guest("gameplan-guest@example.com", "Guest")
		self.outsider = create_member("outsider@example.com", "Outsider")

	def tearDown(self):
		# The rollback lives in the setUp cleanup above; this only restores the session user
		# early, before the other cleanups (e.g. the search-index guard) run.
		frappe.set_user("Administrator")

	@contextmanager
	def as_user(self, user):
		"""Run a block as the given user (doc or name), restoring the session user after."""
		previous = frappe.session.user
		frappe.set_user(_name(user))
		try:
			yield
		finally:
			frappe.set_user(previous)

	@contextmanager
	def as_request(self, path, *, user="Guest", method="GET", **attributes):
		"""Mock an HTTP request and restore its session and local attributes afterwards."""
		request = Request(EnvironBuilder(path=path, method=method).get_environ())
		with patch.multiple(frappe.local, request=request, create=True, **attributes), self.as_user(user):
			yield

	def save_as_admin(self, doc, **values):
		"""Reload and save field changes through document validation as the global admin."""
		with self.as_user(self.admin):
			doc = frappe.get_doc(doc.doctype, doc.name)
			doc.update(values)
			return doc.save()

	def run_as_admin(self, doc, method, *args):
		with self.as_user(self.admin):
			doc = frappe.get_doc(doc.doctype, doc.name)
			return getattr(doc, method)(*args)

	def visibility_impact(self, doc, visibility):
		return self.run_as_admin(doc, "get_visibility_change_impact", visibility)

	def assert_permission(self, doc, action, user, allowed):
		"""Assert frappe.has_permission(doc, action, user) equals `allowed`."""
		user_name = _name(user)
		actual = frappe.has_permission(doc.doctype, action, doc=doc.name, user=user_name)
		verb = "should have" if allowed else "should not have"
		message = f"{user_name} {verb} {action} on {doc.doctype} {doc.name}"
		self.assertEqual(bool(actual), bool(allowed), message)

	def assert_allowed(self, doc, action, user):
		self.assert_permission(doc, action, user, True)

	def assert_not_allowed(self, doc, action, user):
		self.assert_permission(doc, action, user, False)
