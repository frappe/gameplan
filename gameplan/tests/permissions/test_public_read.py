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
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_page,
	create_poll,
	create_space,
	create_task,
	grant_guest_access,
	set_owner,
)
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
	"""The /api/v2/document/<doctype> list route, as frappe's REST handler calls it."""
	frappe.form_dict.update({"fields": '["name"]', "limit": 500})
	try:
		return [row["name"] for row in frappe.api.v2.document_list(doctype)]
	finally:
		frappe.form_dict.pop("fields", None)
		frappe.form_dict.pop("limit", None)


class TestPublicRead(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.public_community = create_community("Public Read Community", visibility=VISIBILITY_GENERAL)
		self.public_space = create_space(
			"Public Read Space", self.public_community, visibility=VISIBILITY_PUBLIC
		)
		self.general_space = create_space("Public Read General Space", self.public_community)
		self.private_space = create_space(
			"Public Read Private Space",
			self.public_community,
			visibility=VISIBILITY_MEMBER_ACCESS,
			members=[self.member],
		)
		self.public_discussion = create_discussion(
			"Public Read Discussion", self.public_space, owner=self.member
		)
		self.public_comment = create_comment(self.public_discussion, owner=self.member)
		self.public_poll = create_poll("Public Read Poll", self.public_discussion, owner=self.member)
		self.task = create_task("Private Task In Public Space", self.public_space, owner=self.member)
		self.task_comment = set_owner(
			frappe.get_doc(
				doctype="GP Comment",
				reference_doctype="GP Task",
				reference_name=self.task.name,
				content="Private task reply",
			).insert(ignore_permissions=True),
			self.member,
		)
		self.hidden = [self.task, self.task_comment]
		for space in (self.general_space, self.private_space):
			discussion = create_discussion(f"Hidden In {space.title}", space, owner=self.member)
			self.hidden += [discussion, create_comment(discussion, owner=self.member)]
		self.public = [self.public_space, self.public_discussion, self.public_comment, self.public_poll]

	def listed_by(self, lister, doctype):
		with self.as_user(ANONYMOUS):
			return {str(name) for name in lister(doctype)}

	def test_public_reads_lists_feed_switch_and_write_denials(self):
		listers = {
			"frappe.get_list": lambda dt: frappe.get_list(dt, pluck="name", limit_page_length=0),
			"extends.client.get_list": lambda dt: [
				row.name for row in get_client_list(doctype=dt, fields=["name"], limit=0)
			],
			"api/v2 document_list": v2_document_list,
		}
		with switched(True):
			for doc in [*self.public, self.public_community]:
				self.assert_allowed(doc, "read", ANONYMOUS)
			for doc in [*self.hidden, self.general_space, self.private_space]:
				self.assert_not_allowed(doc, "read", ANONYMOUS)
			for label, lister in listers.items():
				for doctype in ("GP Discussion", "GP Comment"):
					with self.subTest(path=label, doctype=doctype):
						listed = self.listed_by(lister, doctype)
						self.assertLessEqual(
							{str(d.name) for d in self.public if d.doctype == doctype}, listed
						)
						self.assertFalse(listed & {str(d.name) for d in self.hidden if d.doctype == doctype})
				with self.subTest(path=label, doctype="GP Project"):
					self.assertEqual(self.listed_by(lister, "GP Project"), {str(self.public_space.name)})
			with self.as_user(ANONYMOUS):
				feed = {str(row.name) for row in get_discussions(limit=100)}
				self.assertIn(str(self.public_discussion.name), feed)
				self.assertFalse(feed & {str(d.name) for d in self.hidden if d.doctype == "GP Discussion"})
				condition = frappe.qb.DocType("GP Project").name == "missing-space"
				with patch.object(Engine, "get_permission_query_conditions", return_value=[condition]):
					self.assertEqual(get_client_list(doctype="GP Project", fields=["name"]), [])
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc(
						doctype="GP Comment",
						reference_doctype="GP Discussion",
						reference_name=self.public_discussion.name,
						content="Hello from nobody",
					).insert()
				with self.assertRaises(frappe.PermissionError):
					discussion = frappe.get_doc("GP Discussion", self.public_discussion.name)
					discussion.title = "Defaced"
					discussion.save()

		with switched(False):
			for doc in self.public:
				self.assert_not_allowed(doc, "read", ANONYMOUS)
			with self.as_user(ANONYMOUS):
				self.assertEqual(frappe.get_list("GP Discussion", pluck="name", limit_page_length=0), [])
				self.assertEqual(get_discussions(limit=100), [])

	def test_never_public_tasks_pages_and_replies_for_anonymous_guests_and_members(self):
		page = create_page("Private Page In Public Space", self.public_space, owner=self.member)
		activity = self.task.log_activity("Task Value Changed", data={"field": "status"})
		never_public = [self.task, page, self.task_comment, activity]

		def listed(user, doctype):
			with self.as_user(user):
				return {str(name) for name in frappe.get_list(doctype, pluck="name", limit_page_length=0)}

		with switched(True):
			with self.as_user(ANONYMOUS):
				comments = {str(row.name) for row in public_lists.comments(fields=["name"], limit=1000)}
				self.assertIn(str(self.public_comment.name), comments)
				self.assertNotIn(str(self.task_comment.name), comments)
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
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, state="ungranted_guest"):
					self.assert_not_allowed(doc, "read", self.guest)
					self.assertNotIn(str(doc.name), listed(self.guest, doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [])

			self.guest.add_roles("System Manager")
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, state="global_admin_guest"):
					self.assert_allowed(doc, "read", self.guest)
					self.assertIn(str(doc.name), listed(self.guest, doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [self.guest.name])
			self.guest.remove_roles("System Manager")

			grant_guest_access(self.guest, self.public_space)
			for doc in never_public:
				with self.subTest(doctype=doc.doctype, state="granted_guest"):
					self.assert_allowed(doc, "read", self.guest)
					self.assertIn(str(doc.name), listed(self.guest, doc.doctype))
					self.assertEqual(users_who_can_view_content([self.guest.name], doc), [self.guest.name])
			for user in (self.member, self.guest):
				with self.subTest(user=user.name), self.as_user(user):
					self.assert_allowed(self.task_comment, "read", user)
					self.assertIn(
						str(self.task_comment.name),
						{str(row.name) for row in public_lists.comments(fields=["name"], limit=1000)},
					)

	def test_public_files_route_and_url_rewriting_follow_visibility(self):
		hidden_disc = next(d for d in self.hidden if d.doctype == "GP Discussion")
		pub_img = create_file("public-post.gif", attached_to=self.public_discussion)
		comment_img = create_file("public-reply.gif", attached_to=self.public_comment)
		hidden_img = create_file("general-post.gif", attached_to=hidden_disc)
		loose_img = create_file("loose.gif")
		unprivate_img = create_file("unprivate.gif", attached_to=self.public_discussion, is_private=0)
		foreign_img = create_file("foreign.gif", attached_to=frappe.get_doc("User", self.member.name))
		doctype_only = create_file("doctype-only.gif")
		frappe.db.set_value(
			"File", doctype_only.name, {"attached_to_doctype": "GP Discussion", "attached_to_name": None}
		)

		def fetch(fid, user=ANONYMOUS, on=True):
			with self.as_request("/api/method/gameplan.api.public_file", user=user), switched(on):
				return public_file(fid)

		for file in (pub_img, comment_img):
			with self.subTest(file=file.file_name):
				resp = fetch(file.name)
				self.assertEqual((resp.status_code, b"".join(resp.response)), (200, PIXEL))
				self.assertTrue(resp.headers["Cache-Control"].startswith("private"))
		for label, fid, kwargs in (
			("general", hidden_img.name, {}),
			("loose", loose_img.name, {}),
			("not private", unprivate_img.name, {}),
			("foreign", foreign_img.name, {}),
			("foreign as member", foreign_img.name, {"user": self.member.name}),
			("doctype only", doctype_only.name, {}),
			("missing", "does-not-exist", {}),
			("none", None, {}),
			("off anon", pub_img.name, {"on": False}),
			("off member", pub_img.name, {"user": self.member.name, "on": False}),
		):
			with self.subTest(refused=label), self.assertRaises(frappe.PermissionError):
				fetch(fid, **kwargs)
		self.assertEqual(fetch(hidden_img.name, user=self.member.name).status_code, 200)

		self.public_discussion.db_set(
			"content",
			f'<p><img src="{pub_img.file_url}"></p>'
			f'<p><img src="{pub_img.file_url}?fid={pub_img.name}"></p>'
			f'<p><a href="{loose_img.file_url}?fid={loose_img.name}">x</a></p>'
			'<p><img src="/files/already-public.png"></p>',
		)
		with switched(), self.as_user(ANONYMOUS):
			anon_html = frappe.get_doc("GP Discussion", self.public_discussion.name).as_dict().content
		with switched(), self.as_user(self.member.name):
			member_html = frappe.get_doc("GP Discussion", self.public_discussion.name).as_dict().content
		self.assertEqual(anon_html.count(f'src="{public_file_url(pub_img.name)}"'), 2)
		self.assertNotIn(pub_img.file_url, anon_html)
		self.assertIn("/files/already-public.png", anon_html)
		self.assertNotIn(public_file_url(loose_img.name), anon_html)
		self.assertIn(f'src="{pub_img.file_url}"', member_html)

		self.public_space.reload()
		self.public_space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.PermissionError):
			fetch(pub_img.name)
