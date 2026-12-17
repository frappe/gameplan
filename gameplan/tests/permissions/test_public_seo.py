# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

from html import escape
from io import BytesIO
from unittest.mock import patch

import frappe
from PIL import Image

from gameplan import public_sitemap
from gameplan.public_seo import discussion_path, get_public_page, space_path
from gameplan.share_cards import image as share_image
from gameplan.share_cards import supports, text_font
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import (
	create_comment,
	create_community,
	create_discussion,
	create_poll,
	create_space,
	public_access,
)
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC


class TestPublicSEO(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = create_community("SEO Community", visibility=VISIBILITY_GENERAL)
		self.space = create_space("SEO Space", self.community, visibility=VISIBILITY_PUBLIC)
		self.post = create_discussion(
			"Public SEO title", self.space, content="<p>Public <b>body</b>.</p>", owner=self.member
		)
		self.comment = create_comment(self.post, content="<p>Public reply</p>", owner=self.second_member)
		self.hidden_space = create_space("Secret Space", self.community)
		self.hidden = create_discussion("Secret title", self.hidden_space, content="Secret body")

	def page(self, path, user="Guest"):
		with public_access(), self.as_request(path, user=user):
			return get_public_page()

	def sitemap(self, **params):
		with public_access(), patch.object(frappe.local, "form_dict", frappe._dict(params)):
			return public_sitemap.get_context(frappe._dict())

	def test_html_contains_public_content_and_safe_metadata(self):
		seo = self.page(discussion_path(self.post))
		head = frappe.render_template("gameplan/templates/public/head.html", {"seo": seo})
		body = frappe.render_template("gameplan/templates/public/body.html", {"seo": seo})
		self.assertIn("Public SEO title", head)
		self.assertIn('rel="canonical"', head)
		self.assertIn('property="og:description"', head)
		self.assertIn('property="og:image"', head)
		self.assertIn('name="twitter:card"', head)
		self.assertIn("Public <b>body</b>", body)
		self.assertIn("Public reply", body)
		# Authors by the names the app shows, and dates a reader can read.
		self.assertIn(self.member.full_name, body)
		self.assertIn(self.second_member.full_name, body)
		self.assertIn(frappe.utils.format_date(self.post.creation, "d MMMM yyyy"), body)
		self.assertNotIn(self.member.name, head + body)
		self.assertNotIn(self.second_member.name, head + body)
		self.assertNotIn("Secret", head + body)

	def render(self, seo):
		return {
			part: frappe.render_template(f"gameplan/templates/public/{part}.html", {"seo": seo})
			for part in ("head", "body")
		}

	def test_list_pages_name_the_place_and_describe_it_without_repeating_the_title(self):
		space_page = self.page(space_path(self.space))
		html = self.render(space_page)
		self.assertIn("<h1>SEO Space</h1>", html["body"])
		self.assertIn("<title>SEO Space — Gameplan</title>", html["head"])
		self.assertEqual(space_page.description, "Discussions in SEO Space.")
		self.assertIn('property="og:description" content="Discussions in SEO Space."', html["head"])
		frappe.db.set_value("GP Project", self.space.name, "description", "<p>Where we talk SEO.</p>")
		self.assertEqual(self.page(space_path(self.space)).description, "Where we talk SEO.")
		community_page = self.page(f"/g/community/{self.community.name}/discussions")
		self.assertEqual(community_page.description, "Discussions in SEO Community.")
		self.assertIn("<h1>SEO Community</h1>", self.render(community_page)["body"])

	def test_the_landing_page_lists_public_discussions_like_the_app(self):
		landing = self.page("/g")
		body = self.render(landing)["body"]
		self.assertIn("<h1>All discussions</h1>", body)
		self.assertIn("Public SEO title", body)
		self.assertNotIn("Secret title", body)
		self.assertEqual(landing.description, "Public discussions on Gameplan.")

	def test_excerpts_end_at_a_word_with_an_ellipsis(self):
		words = " ".join(f"word{i}" for i in range(60))
		create_discussion("Long post", self.space, content=f"<p>{words}</p>")
		seo = self.page(space_path(self.space))
		excerpt = next(row.excerpt for row in seo.rows if row.title == "Long post")
		self.assertLessEqual(len(excerpt), 160)
		self.assertTrue(excerpt.endswith("…"))
		self.assertIn(excerpt[:-1].rsplit(" ", 1)[1], words.split())
		self.assertNotIn("…", self.page(discussion_path(self.post)).description)

	def test_poll_results_are_whole_percentages(self):
		poll = create_poll("Rounded question", self.post)
		frappe.db.set_value("GP Poll Option", poll.options[0].name, "percentage", 40.0)
		frappe.db.set_value("GP Poll Option", poll.options[1].name, "percentage", 33.33)
		body = self.render(self.page(discussion_path(self.post)))["body"]
		self.assertIn("Yes: 40%", body)
		self.assertIn("No: 33%", body)

	def test_page_label_shows_only_when_there_is_more_than_one_page(self):
		self.assertNotIn("Page 1", self.render(self.page(discussion_path(self.post)))["body"])
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			create_comment(self.post, content="<p>Later reply</p>")
			body = self.render(self.page(discussion_path(self.post)))["body"]
		self.assertIn("Page 1", body)

	def test_share_image_is_served_only_for_public_discussions(self):
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			response = share_image(str(self.post.name))
			self.assertEqual(response.mimetype, "image/png")
			self.assertEqual(response.headers["Cache-Control"], "private, no-store")
			self.assertEqual(Image.open(BytesIO(response.data)).size, (1200, 630))
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.hidden.name))

	def test_share_image_is_disabled_with_public_access(self):
		with public_access(False), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.post.name))

	def test_share_image_cannot_be_read_after_space_becomes_private(self):
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			share_image(str(self.post.name))
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.post.name))

	def test_share_image_changes_when_public_content_changes(self):
		before = self.page(discussion_path(self.post)).image_url
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			first = share_image(str(self.post.name)).data
		frappe.db.set_value("GP Discussion", self.post.name, "content", "<p>New public content</p>")
		after = self.page(discussion_path(self.post)).image_url
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			second = share_image(str(self.post.name)).data
		self.assertNotEqual(before, after)
		self.assertNotEqual(first, second)

	def test_share_card_names_the_author_and_the_place(self):
		with (
			public_access(),
			self.as_request("/api/method/gameplan.share_cards.image", user="Guest"),
			patch("gameplan.share_cards.render_card", return_value=b"png") as render,
			# Kept out of the card cache, which the other tests read real images from.
			patch.object(frappe.cache, "get_value", return_value=None),
			patch.object(frappe.cache, "set_value"),
		):
			share_image(str(self.post.name))
		card = render.call_args.kwargs
		self.assertEqual(card["author"], self.member.full_name)
		self.assertEqual(card["place"], "SEO Community · SEO Space")

	def test_share_card_font_fallback_never_draws_missing_glyph_boxes(self):
		for text in ("हिन्दी में चर्चा", "中文讨论", "مرحبا", "Hello 😊"):
			rendered, face = text_font(text, "Regular", 36)
			self.assertTrue(all(supports(face, char) for char in rendered))
		with patch("gameplan.share_cards.fallback_font", return_value=None):
			rendered, face = text_font("中文", "Regular", 36)
			self.assertTrue(all(supports(face, char) for char in rendered))

	def test_signed_in_private_pages_have_no_public_payload(self):
		self.assertIsNone(self.page(discussion_path(self.hidden), user=self.admin.name))

	def test_private_and_missing_links_are_not_found(self):
		for path in (
			discussion_path(self.hidden),
			space_path(self.hidden_space),
			discussion_path(self.post).replace(str(self.post.name) + "/", "999999999/"),
		):
			with self.subTest(path=path), self.assertRaises(frappe.DoesNotExistError):
				self.page(path)

	def test_metadata_escapes_markup_and_body_removes_document_tags(self):
		frappe.db.set_value(
			"GP Discussion",
			self.post.name,
			{
				"title": '<script>alert("title")</script>',
				"content": '<meta http-equiv="refresh" content="0;url=https://evil.test"><p>Safe</p><a href="https://example.com">Link</a>',
			},
		)
		seo = self.page(discussion_path(self.post))
		head = frappe.render_template("gameplan/templates/public/head.html", {"seo": seo})
		self.assertNotIn("<script>", head)
		self.assertNotIn("<meta", seo.discussion.content)
		self.assertIn('rel="ugc nofollow noopener noreferrer"', seo.discussion.content)

	def test_stale_slug_and_space_redirect_to_the_current_public_url(self):
		path = discussion_path(self.post).replace(self.post.slug, "old-slug")
		with self.assertRaises(frappe.Redirect) as redirect:
			self.page(path)
		self.assertEqual(redirect.exception.http_status_code, 301)
		self.assertEqual(frappe.flags.redirect_location, discussion_path(self.post))

	def test_unicode_identifiers_do_not_redirect_to_themselves(self):
		community = create_community("Café", visibility=VISIBILITY_GENERAL)
		space = create_space("International", community, visibility=VISIBILITY_PUBLIC)
		post = create_discussion("An international discussion", space)
		path = discussion_path(post)
		self.assertIn("caf%C3%A9", path)
		self.assertEqual(self.page(path).path, path)

	def test_replies_have_real_pagination_and_distinct_canonicals(self):
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			create_comment(self.post, content="<p>Later reply</p>")
			first = self.page(discussion_path(self.post))
			second = self.page(discussion_path(self.post) + "?page=2")
		self.assertEqual(first.next, discussion_path(self.post) + "?page=2")
		self.assertIn("?page=2", second.url)
		self.assertEqual(second.previous, discussion_path(self.post))
		self.assertEqual(second.comments[0].content, "<p>Later reply</p>")

	def test_polls_remain_reachable_when_there_are_no_more_comments(self):
		create_poll("First question", self.post)
		create_poll("Second question", self.post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			first = self.page(discussion_path(self.post))
			second = self.page(discussion_path(self.post) + "?page=2")
		self.assertTrue(first.next)
		self.assertEqual(second.comments, [])
		self.assertEqual(second.polls[0].title, "Second question")
		body = frappe.render_template("gameplan/templates/public/body.html", {"seo": second})
		self.assertIn("Second question", body)
		self.assertIn("Yes", body)

	def test_direct_reply_links_redirect_to_the_reply_page(self):
		comment = create_comment(self.post, content="Later reply")
		with patch("gameplan.public_seo.PAGE_SIZE", 1), self.assertRaises(frappe.Redirect) as redirect:
			self.page(discussion_path(self.post) + f"?comment={comment.name}")
		# Temporary: deleting an earlier reply moves this one to another page.
		self.assertEqual(redirect.exception.http_status_code, 302)
		self.assertEqual(
			frappe.flags.redirect_location, discussion_path(self.post) + f"?page=2&comment={comment.name}"
		)

	def test_members_keep_the_unpaginated_view_and_their_link_parameters(self):
		comment = create_comment(self.post, content="Later reply")
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			seo = self.page(discussion_path(self.post) + f"?comment={comment.name}", user=self.member.name)
		self.assertEqual(seo.page, 1)
		stale = discussion_path(self.post).replace(self.post.slug, "old-slug")
		with self.assertRaises(frappe.Redirect) as redirect:
			self.page(stale + "?draft=comment&fromSearch=1", user=self.member.name)
		self.assertEqual(redirect.exception.http_status_code, 301)
		self.assertEqual(
			frappe.flags.redirect_location, discussion_path(self.post) + "?draft=comment&fromSearch=1"
		)
		with self.assertRaises(frappe.Redirect):
			self.page(stale + "?fromSearch=1")
		self.assertEqual(frappe.flags.redirect_location, discussion_path(self.post) + "?fromSearch=1")

	def test_titles_without_a_slug_have_a_path_that_does_not_redirect(self):
		post = create_discussion("你好 🌟", self.space)
		self.assertFalse(post.slug)
		path = discussion_path(post)
		self.assertTrue(path.endswith(f"/discussion/{post.name}"))
		for request_path in (path, path + "/"):
			with self.subTest(path=request_path):
				self.assertEqual(self.page(request_path).path, path)
		frappe.db.set_value("GP Discussion", post.name, "slug", None)
		self.assertEqual(self.page(path).path, path)
		urls = [link.loc for link in self.sitemap(section="discussions", page="1").links]
		self.assertIn(frappe.utils.get_url(path), urls)

	def test_the_opening_post_poll_is_on_page_one_and_thread_polls_paginate_like_the_app(self):
		opening = create_poll("Opening question", self.post)
		frappe.db.set_value("GP Poll", opening.name, "opening_post", 1)
		create_poll("First thread question", self.post)
		later = create_poll("Later thread question", self.post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			first = self.page(discussion_path(self.post))
			second = self.page(discussion_path(self.post) + "?page=2")
			self.assertEqual(self.page(discussion_path(self.post) + f"?poll={opening.name}").page, 1)
			with self.assertRaises(frappe.Redirect):
				self.page(discussion_path(self.post) + f"?poll={later.name}")
		self.assertEqual([p.title for p in first.polls], ["Opening question", "First thread question"])
		self.assertEqual([p.title for p in second.polls], ["Later thread question"])
		self.assertEqual(
			frappe.flags.redirect_location, discussion_path(self.post) + f"?page=2&poll={later.name}"
		)

	def test_authors_without_a_public_profile_are_shown_as_unknown(self):
		frappe.db.set_value("GP User Profile", {"user": self.member.name}, "enabled", 0)
		seo = self.page(discussion_path(self.post))
		body = frappe.render_template("gameplan/templates/public/body.html", {"seo": seo})
		self.assertEqual(seo.discussion.author_name, "Unknown")
		self.assertNotIn("None", body)
		self.assertNotIn(self.member.name, body)

	def test_embedded_polls_follow_their_comment_page_and_links(self):
		draft = escape(
			frappe.as_json(
				{"title": "Later embedded question", "options": [{"title": "Yes"}, {"title": "No"}]}
			),
			quote=True,
		)
		comment = create_comment(
			self.post, content=f'<p>Later reply</p><div data-type="poll" data-poll-draft="{draft}"></div>'
		)
		poll = frappe.db.get_value("GP Poll", {"comment": comment.name})
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			first = self.page(discussion_path(self.post))
			second = self.page(discussion_path(self.post) + "?page=2")
			self.assertEqual(first.polls, [])
			self.assertEqual([str(p.name) for p in second.polls], [str(poll)])
			with self.assertRaises(frappe.Redirect):
				self.page(discussion_path(self.post) + f"?poll={poll}")
			self.assertEqual(
				frappe.flags.redirect_location, discussion_path(self.post) + f"?page=2&poll={poll}"
			)
			frappe.db.set_value("GP Comment", comment.name, "deleted_at", frappe.utils.now())
			self.assertEqual(self.page(discussion_path(self.post) + "?page=2").polls, [])

	def test_edits_and_deleted_replies_are_reflected_in_the_next_render(self):
		self.page(discussion_path(self.post))
		frappe.db.set_value("GP Discussion", self.post.name, "content", "<p>Updated body</p>")
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		seo = self.page(discussion_path(self.post))
		body = frappe.render_template("gameplan/templates/public/body.html", {"seo": seo})
		self.assertIn("Updated body", body)
		self.assertNotIn("Public reply", body)
		self.assertIn("This message is deleted.", body)

	def test_archiving_a_space_removes_its_public_html_and_sitemap_urls(self):
		self.space.archive()
		with self.assertRaises(frappe.DoesNotExistError):
			self.page(discussion_path(self.post))
		data = self.sitemap(section="discussions", page="1")
		self.assertFalse(any(discussion_path(self.post) in link.loc for link in data.links))

	def test_invalid_and_empty_pages_are_not_found(self):
		for page in ("0", "-1", "bad", "999999999", "2"):
			with self.subTest(page=page), self.assertRaises(frappe.DoesNotExistError):
				self.page(discussion_path(self.post) + "?page=" + page)

	def test_community_and_space_feeds_link_to_public_discussions(self):
		for path in (f"/g/community/{self.community.name}/discussions", space_path(self.space)):
			seo = self.page(path)
			self.assertIn(discussion_path(self.post), [row.path for row in seo.rows])
			self.assertNotIn(self.hidden.title, [row.title for row in seo.rows])

	def test_sitemap_uses_anonymous_permissions_even_for_an_admin(self):
		data = self.sitemap(section="discussions", page="1")
		urls = [link.loc for link in data.links]
		self.assertTrue(any(discussion_path(self.post) in url for url in urls))
		self.assertFalse(any(discussion_path(self.hidden) in url for url in urls))
		self.assertEqual(frappe.session.user, "Administrator")

	def test_empty_discussion_sitemap_does_not_generate_empty_in_queries(self):
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			data = self.sitemap(section="discussions", page="1")
		self.assertEqual(data.links, [])
		for call in sql.call_args_list:
			self.assertNotRegex(str(call.args[0]), r"\bIN\s*\(\s*\)")
		with self.assertRaises(frappe.DoesNotExistError):
			self.sitemap(section="discussions", page="2")

	def test_public_rendering_preserves_the_real_session_and_request(self):
		session = frappe.local.session
		form_dict = frappe.local.form_dict
		snapshot = dict(session)
		self.sitemap(section="discussions", page="1")
		self.assertIs(frappe.local.session, session)
		self.assertEqual(dict(session), snapshot)
		self.assertIs(frappe.local.form_dict, form_dict)

	def test_sitemap_and_html_follow_visibility_changes_without_a_cache(self):
		self.sitemap(section="discussions", page="1")
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.DoesNotExistError):
			self.page(discussion_path(self.post))
		data = self.sitemap(section="discussions", page="1")
		self.assertFalse(any(discussion_path(self.post) in link.loc for link in data.links))

	def test_sitemap_index_splits_large_collections(self):
		with patch.object(public_sitemap, "SITEMAP_SIZE", 1):
			index = self.sitemap()
		self.assertTrue(index.sitemaps)
		self.assertTrue(any("section=discussions" in url for url in index.sitemaps))

	def test_disabled_site_has_an_empty_sitemap(self):
		with public_access(False):
			data = public_sitemap.get_context(frappe._dict())
		self.assertEqual(data.links, [])
		self.assertEqual(data.sitemaps, [])
