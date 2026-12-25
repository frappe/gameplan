# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Shared base for all Gameplan tests: personas + permission assertions."""

from contextlib import contextmanager

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from gameplan.tests.fixtures import _name, create_admin, create_guest, create_member
from gameplan.tests.search_isolation import guard_real_index

_MISSING = object()


@contextmanager
def local_values(**values):
	"""Set frappe.local attributes for a block and put back what was there before.

	Do not use `mock.patch(frappe.local, ..., create=True)` for this. frappe.local keeps its
	values outside `__dict__`, so patch deletes the attribute on exit instead of restoring
	it, and a later test finds `frappe.local.request_ip` or `response_headers` missing.
	"""
	previous = {name: getattr(frappe.local, name, _MISSING) for name in values}
	try:
		for name, value in values.items():
			setattr(frappe.local, name, value)
		yield
	finally:
		for name, value in previous.items():
			if value is _MISSING:
				delattr(frappe.local, name)
			else:
				setattr(frappe.local, name, value)


def _restore_session_and_rollback():
	frappe.set_user("Administrator")
	frappe.db.rollback()


class GameplanTestCase(IntegrationTestCase):
	"""Base test case wiring up the standard persona cast and permission helpers.

	Personas (created and committed once per class, shared by its tests):
	- admin: Gameplan Admin (global admin)
	- member: Gameplan Member, the owner of test content
	- second_member: another Gameplan Member
	- guest: Gameplan Guest
	- outsider: Gameplan Member outside every community/space

	Each test rolls back to that committed baseline. A test that changes a persona's
	roles or fields must call `restore_users_after_test`, because the rollback leaves
	Frappe's Redis user cache and the shared persona documents as the test left them.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		# create_user is idempotent, so only the first class on a site inserts anything.
		# Inserting a User commits anyway (GP User Profile's after_insert hook); this
		# commit also keeps the roles and profiles below out of every test's rollback.
		cls.admin = create_admin()
		cls.member = create_member("member@example.com", "Member")
		cls.second_member = create_member("member2@example.com", "Second Member")
		cls.guest = create_guest("gameplan-guest@example.com", "Guest")
		cls.outsider = create_member("outsider@example.com", "Outsider")
		frappe.db.commit()
		for persona in cls._personas():
			frappe.clear_cache(user=persona.name)

	@classmethod
	def _personas(cls):
		return (cls.admin, cls.member, cls.second_member, cls.guest, cls.outsider)

	def setUp(self):
		# Registered before anything else, so it runs last (cleanups are LIFO) and — unlike
		# tearDown — still runs when setUp itself raises.
		self.addCleanup(_restore_session_and_rollback)
		frappe.set_user("Administrator")
		# The SQLite search index is a file outside the MariaDB transaction, so a leak
		# into it survives rollback. Guarding here rather than only in the search tests is
		# deliberate: the leak arrives through frappe's update_doc_index doc_event, so any
		# test that saves a discussion, comment, task or page can cause it.
		guard_real_index(self)

	def tearDown(self):
		# The rollback lives in the setUp cleanup above; this only restores the session user
		# early, before the other cleanups (e.g. the search-index guard) run.
		frappe.set_user("Administrator")

	def restore_users_after_test(self, *users):
		"""Undo this test's changes to `users`, including what outlives the rollback.

		Roles and User documents are cached in Redis, and the persona documents are shared
		by every test in the class, so all three are refreshed after the rollback.
		"""
		names = {_name(user) for user in users}

		def restore():
			frappe.db.rollback()
			for name in names:
				frappe.clear_cache(user=name)
				frappe.clear_document_cache("User", name)
			for persona in self._personas():
				if persona.name in names:
					persona.reload()

		self.addCleanup(restore)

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
	def as_request(self, path, *, user="Guest", method="GET", headers=None, **attributes):
		"""Mock an HTTP request and restore its session and local attributes afterwards."""
		request = Request(EnvironBuilder(path=path, method=method, headers=headers).get_environ())
		with local_values(request=request, **attributes), self.as_user(user):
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
