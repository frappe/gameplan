# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""The About-dialog version read, which `/g` runs on every page render.

Git cannot always answer for a deployed checkout. A failed git call used to write an
Error Log row on every page load, which drowned real tracebacks in "Git Command Error"
noise and made a broken login look like it produced no traceback at all.
"""

from unittest.mock import patch

import frappe
from frappe.client import get_count
from frappe.tests import UnitTestCase

import gameplan
from gameplan.www.g import APP_VERSION_CACHE_KEY, get_app_version, run_git_command


class TestAppVersion(UnitTestCase):
	def test_the_version_survives_git_failing_and_is_read_once(self):
		"""Reading it costs four git processes, and `/g` asks for it on every render."""
		frappe.cache.delete_value(APP_VERSION_CACHE_KEY)
		self.addCleanup(frappe.cache.delete_value, APP_VERSION_CACHE_KEY)
		with patch("gameplan.www.g.run_git_command", return_value="") as git:
			version = get_app_version()
			calls = git.call_count
			self.assertEqual(get_app_version(), version)

		self.assertEqual((version["branch"], version["version"]), ("", gameplan.__version__))
		self.assertEqual(git.call_count, calls)

	def test_a_failing_git_command_returns_empty_and_writes_no_error_log(self):
		before = get_count("Error Log")
		self.assertEqual(run_git_command("rev-parse", "--verify", "no-such-ref"), "")
		self.assertEqual(get_count("Error Log"), before)

	def test_git_being_unreachable_is_quiet_too(self):
		before = get_count("Error Log")
		with patch("subprocess.check_output", side_effect=OSError("no such executable")):
			self.assertEqual(run_git_command("rev-parse", "HEAD"), "")
		self.assertEqual(get_count("Error Log"), before)

	def test_an_unexpected_failure_keeps_its_traceback(self):
		"""Only the expected git failures are silent. Anything else still gets logged,
		and is still swallowed: `get_boot` must not take /g down over version info."""
		before = get_count("Error Log")
		with patch("subprocess.check_output", side_effect=MemoryError("boom")):
			self.assertEqual(run_git_command("rev-parse", "HEAD"), "")
		self.assertEqual(get_count("Error Log"), before + 1)
