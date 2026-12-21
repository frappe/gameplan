# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Anonymous reads and public file URLs agree across role checks, hooks, lists, and feeds."""

from unittest.mock import patch

import frappe
import frappe.api.v2
from frappe.database.query import Engine

from gameplan import public_lists
from gameplan.api import public_file
from gameplan.extends.client import get_list as get_client_list
from gameplan.gameplan.doctype.gp_discussion.api import get_discussions
from gameplan.permissions import users_who_can_view_content
from gameplan.public_payload import public_file_url
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import public_access as switched
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC

ANONYMOUS = "Guest"
PIXEL = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,"


def create_file(name, *, attached_to=None, is_private=1):
	return frappe.get_doc(
		doctype="File",
		file_name=name,
		content=PIXEL,
		is_private=is_private,
		attached_to_doctype=attached_to and attached_to.doctype,
		attached_to_name=attached_to and attached_to.name,
	).insert(ignore_permissions=True)


def v2_document_list(doctype):
	frappe.form_dict.update({"fields": '["name"]', "limit": 500})
	try:
		return [row["name"] for row in frappe.api.v2.document_list(doctype)]
	finally:
		for k in ("fields", "limit"):
			frappe.form_dict.pop(k, None)


class TestPublicRead(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.public_community = fx.create_community("Public Read Community", visibility=VISIBILITY_GENERAL)
		self.public_space = fx.create_space(
			"Public Read Space", self.public_community, visibility=VISIBILITY_PUBLIC
		)
		self.general_space = fx.create_space("Public Read General Space", self.public_community)
		self.private_space = fx.create_space(
			"Public Read Private Space",
			self.public_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.public_discussion = fx.create_discussion(
			"Public Read Discussion", self.public_space, owner=self.member
		)
		self.public_comment = fx.create_comment(self.public_discussion, owner=self.member)
		self.public_poll = fx.create_poll("Public Read Poll", self.public_discussion, owner=self.member)
		self.task = fx.create_task("Private Task In Public Space", self.public_space, owner=self.member)
		self.task_comment = fx.set_owner(
			frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Task",
				reference_name=self.task.name,
				content="Private reply",
			).insert(ignore_permissions=True),
			self.member,
		)
		self.hidden = [self.task, self.task_comment]
		for sp in (self.general_space, self.private_space):
			d = fx.create_discussion(f"Hidden In {sp.title}", sp, owner=self.member)
			self.hidden += [d, fx.create_comment(d, owner=self.member)]
		self.public = [self.public_space, self.public_discussion, self.public_comment, self.public_poll]

	def test_public_reads_lists_feed_switch_and_write_denials(self):
		listers = (
			lambda dt: frappe.get_list(dt, pluck="name", limit_page_length=0),
			lambda dt: [r.name for r in get_client_list(doctype=dt, fields=["name"], limit=0)],
			v2_document_list,
		)
		with switched(True):
			for doc in (*self.public, self.public_community):
				self.assert_allowed(doc, "read", ANONYMOUS)
			for doc in (*self.hidden, self.general_space, self.private_space):
				self.assert_not_allowed(doc, "read", ANONYMOUS)
			with self.as_user(ANONYMOUS):
				for lister in listers:
					for dt in ("GP Discussion", "GP Comment"):
						listed = {str(n) for n in lister(dt)}
						self.assertLessEqual({str(d.name) for d in self.public if d.doctype == dt}, listed)
						self.assertFalse(listed & {str(d.name) for d in self.hidden if d.doctype == dt})
					self.assertEqual({str(n) for n in lister("GP Project")}, {str(self.public_space.name)})
				feed = {str(r.name) for r in get_discussions(limit=100)}
				self.assertIn(str(self.public_discussion.name), feed)
				self.assertFalse(feed & {str(d.name) for d in self.hidden if d.doctype == "GP Discussion"})
				cond = frappe.qb.DocType("GP Project").name == "missing-space"
				with patch.object(Engine, "get_permission_query_conditions", return_value=[cond]):
					self.assertEqual(get_client_list(doctype="GP Project", fields=["name"]), [])
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc(
						doctype="GP Comment",
						reference_doctype="GP Discussion",
						reference_name=self.public_discussion.name,
						content="x",
					).insert()
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc("GP Discussion", self.public_discussion.name).update(
						{"title": "Defaced"}
					).save()
		with switched(False):
			for doc in self.public:
				self.assert_not_allowed(doc, "read", ANONYMOUS)
			with self.as_user(ANONYMOUS):
				self.assertEqual(
					(
						frappe.get_list("GP Discussion", pluck="name", limit_page_length=0),
						get_discussions(limit=100),
					),
					([], []),
				)

	def test_never_public_tasks_pages_and_replies_for_anonymous_guests_and_members(self):
		self.restore_users_after_test(self.guest)
		page = fx.create_page("Private Page In Public Space", self.public_space, owner=self.member)
		act = self.task.log_activity("Task Value Changed", data={"field": "status"})
		never_pub = (self.task, page, self.task_comment, act)

		def listed(user, dt):
			with self.as_user(user):
				return {str(n) for n in frappe.get_list(dt, pluck="name", limit_page_length=0)}

		with switched(True):
			with self.as_user(ANONYMOUS):
				comments = {str(r.name) for r in public_lists.comments(fields=["name"], limit=1000)}
				self.assertTrue(
					str(self.public_comment.name) in comments and str(self.task_comment.name) not in comments
				)
				self.assertEqual(public_lists.comments(filters={"reference_doctype": "GP Task"}), [])
				self.assertEqual(
					str(frappe.api.v2.read_doc("GP Comment", str(self.public_comment.name)).name),
					str(self.public_comment.name),
				)
				with self.assertRaises(frappe.PermissionError):
					frappe.api.v2.read_doc("GP Comment", str(self.task_comment.name))
			self.assert_allowed(self.public_discussion, "read", self.guest)
			self.assertIn(str(self.public_discussion.name), listed(self.guest, "GP Discussion"))
			self.assertIn(str(self.public_comment.name), listed(self.guest, "GP Comment"))
			for state, setup, allowed in (
				("ungranted", lambda: None, False),
				("admin_guest", lambda: self.guest.add_roles("System Manager"), True),
				(
					"granted",
					lambda: (
						self.guest.remove_roles("System Manager"),
						fx.grant_guest_access(self.guest, self.public_space),
					),
					True,
				),
			):
				setup()
				for doc in never_pub:
					with self.subTest(state=state, doctype=doc.doctype):
						(self.assert_allowed if allowed else self.assert_not_allowed)(doc, "read", self.guest)
						self.assertEqual(str(doc.name) in listed(self.guest, doc.doctype), allowed)
						self.assertEqual(
							users_who_can_view_content([self.guest.name], doc),
							[self.guest.name] if allowed else [],
						)
			for user in (self.member, self.guest):
				with self.as_user(user):
					self.assert_allowed(self.task_comment, "read", user)
					self.assertIn(
						str(self.task_comment.name),
						{str(r.name) for r in public_lists.comments(fields=["name"], limit=1000)},
					)

	def test_public_files_route_and_url_rewriting_follow_visibility(self):
		hidden_disc = next(d for d in self.hidden if d.doctype == "GP Discussion")
		pub_img = create_file("public-post.gif", attached_to=self.public_discussion)
		comm_img = create_file("public-reply.gif", attached_to=self.public_comment)
		hid_img = create_file("general-post.gif", attached_to=hidden_disc)
		loose = create_file("loose.gif")
		unpriv = create_file("unprivate.gif", attached_to=self.public_discussion, is_private=0)
		foreign = create_file("foreign.gif", attached_to=frappe.get_doc("User", self.member.name))
		dt_only = create_file("doctype-only.gif")
		frappe.db.set_value(
			"File", dt_only.name, {"attached_to_doctype": "GP Discussion", "attached_to_name": None}
		)

		def fetch(fid, user=ANONYMOUS, on=True):
			with self.as_request("/api/method/gameplan.api.public_file", user=user), switched(on):
				return public_file(fid)

		for f in (pub_img, comm_img):
			resp = fetch(f.name)
			self.assertEqual((resp.status_code, b"".join(resp.response)), (200, PIXEL))
			self.assertTrue(resp.headers["Cache-Control"].startswith("private"))
		for fid, kw in (
			(hid_img.name, {}),
			(loose.name, {}),
			(unpriv.name, {}),
			(foreign.name, {}),
			(foreign.name, {"user": self.member.name}),
			(dt_only.name, {}),
			("does-not-exist", {}),
			(None, {}),
			(pub_img.name, {"on": False}),
			(pub_img.name, {"user": self.member.name, "on": False}),
		):
			with self.assertRaises(frappe.PermissionError):
				fetch(fid, **kw)
		self.assertEqual(fetch(hid_img.name, user=self.member.name).status_code, 200)

		self.public_discussion.db_set(
			"content",
			f'<p><img src="{pub_img.file_url}"></p>'
			f'<p><img src="{pub_img.file_url}?fid={pub_img.name}"></p>'
			f'<p><a href="{loose.file_url}?fid={loose.name}">x</a></p>'
			'<p><img src="/files/already-public.png"></p>',
		)
		with switched(), self.as_user(ANONYMOUS):
			anon_html = frappe.get_doc("GP Discussion", self.public_discussion.name).as_dict().content
		with switched(), self.as_user(self.member.name):
			mem_html = frappe.get_doc("GP Discussion", self.public_discussion.name).as_dict().content
		self.assertEqual(anon_html.count(f'src="{public_file_url(pub_img.name)}"'), 2)
		self.assertTrue(pub_img.file_url not in anon_html and "/files/already-public.png" in anon_html)
		self.assertTrue(
			public_file_url(loose.name) not in anon_html and f'src="{pub_img.file_url}"' in mem_html
		)

		self.public_space.reload()
		self.public_space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.PermissionError):
			fetch(pub_img.name)
