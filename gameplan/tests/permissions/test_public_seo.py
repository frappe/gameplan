# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

from html import escape
from io import BytesIO
from unittest.mock import patch

import frappe
from PIL import Image

from gameplan.public_seo import discussion_path, get_public_page, is_crawler, space_path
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
from gameplan.www import g
from gameplan.www import gameplan_sitemap as public_sitemap

BROWSERS = (
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
	" (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
	"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15"
	" (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
	"Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
	"Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15"
	" (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
	"Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36"
	" (KHTML, like Gecko) SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36",
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
	" (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
)
CRAWLERS = (
	"Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
	"Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36"
	" (KHTML, like Gecko) Chrome/131.0.6778.69 Mobile Safari/537.36"
	" (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
	"Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
	"DuckDuckBot/1.1; (+http://duckduckgo.com/duckduckbot.html)",
	"facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
	"Twitterbot/1.0",
	"Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
	"Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
	"WhatsApp/2.23.20.0",
	"Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
	"",
)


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

	def render(self, seo):
		return {
			part: frappe.render_template(f"gameplan/templates/public/{part}.html", {"seo": seo})
			for part in ("head", "body")
		}

	def test_crawler_detection_body_gating_html_metadata_excerpts_polls_and_sanitization(self):
		for ua in BROWSERS:
			self.assertFalse(is_crawler(ua), ua)
		for ua in CRAWLERS:
			self.assertTrue(is_crawler(ua), ua)

		def g_context(ua, path):
			headers = {}
			with (
				public_access(),
				self.as_request(path, headers={"User-Agent": ua}, response_headers=headers),
				patch.object(frappe.db, "commit"),
			):
				return g.get_context(), headers

		crawler_ctx, crawler_hdr = g_context(CRAWLERS[0], discussion_path(self.post))
		browser_ctx, browser_hdr = g_context(BROWSERS[0], discussion_path(self.post))
		priv_ctx, _ = g_context(BROWSERS[0], discussion_path(self.hidden))
		self.assertEqual((crawler_ctx.render_public_body, crawler_hdr["Vary"]), (True, "User-Agent"))
		self.assertEqual(
			(browser_ctx.render_public_body, browser_ctx.seo.discussion.title, browser_hdr["Vary"]),
			(False, "Public SEO title", "User-Agent"),
		)
		self.assertEqual(
			(priv_ctx.http_status_code, priv_ctx.seo, priv_ctx.render_public_body), (404, None, False)
		)

		html = self.render(self.page(discussion_path(self.post)))
		for expected in (
			"Public SEO title",
			'rel="canonical"',
			'property="og:description"',
			'property="og:image"',
			'name="twitter:card"',
		):
			self.assertIn(expected, html["head"])
		for expected in (
			"Public <b>body</b>",
			"Public reply",
			self.member.full_name,
			self.second_member.full_name,
			frappe.utils.format_date(self.post.creation, "d MMMM yyyy"),
		):
			self.assertIn(expected, html["body"])
		self.assertNotIn("Page 1", html["body"])
		for secret in (self.member.name, self.second_member.name, "Secret"):
			self.assertNotIn(secret, html["head"] + html["body"])

		space_page = self.page(space_path(self.space))
		space_html = self.render(space_page)
		self.assertIn("<h1>SEO Space</h1>", space_html["body"])
		self.assertIn("<title>SEO Space — Gameplan</title>", space_html["head"])
		self.assertEqual(space_page.description, "Discussions in SEO Space.")
		self.assertIn('property="og:description" content="Discussions in SEO Space."', space_html["head"])
		frappe.db.set_value("GP Project", self.space.name, "description", "<p>Where we talk SEO.</p>")
		self.assertEqual(self.page(space_path(self.space)).description, "Where we talk SEO.")

		comm_path = f"/g/community/{self.community.name}/discussions"
		comm_page = self.page(comm_path)
		self.assertEqual(comm_page.description, "Discussions in SEO Community.")
		self.assertIn("<h1>SEO Community</h1>", self.render(comm_page)["body"])
		for path in (comm_path, space_path(self.space)):
			rows = self.page(path).rows
			self.assertIn(discussion_path(self.post), [r.path for r in rows])
			self.assertNotIn(self.hidden.title, [r.title for r in rows])

		landing = self.page("/g")
		landing_body = self.render(landing)["body"]
		self.assertIn("<h1>All discussions</h1>", landing_body)
		self.assertIn("Public SEO title", landing_body)
		self.assertNotIn("Secret title", landing_body)
		self.assertEqual(landing.description, "Public discussions on Gameplan.")

		words = " ".join(f"word{i}" for i in range(60))
		create_discussion("Long post", self.space, content=f"<p>{words}</p>")
		excerpt = next(r.excerpt for r in self.page(space_path(self.space)).rows if r.title == "Long post")
		self.assertLessEqual(len(excerpt), 160)
		self.assertTrue(excerpt.endswith("…"))
		self.assertIn(excerpt[:-1].rsplit(" ", 1)[1], words.split())
		self.assertNotIn("…", self.page(discussion_path(self.post)).description)

		poll = create_poll("Rounded question", self.post)
		frappe.db.set_value("GP Poll Option", poll.options[0].name, "percentage", 40.0)
		frappe.db.set_value("GP Poll Option", poll.options[1].name, "percentage", 33.33)
		poll_body = self.render(self.page(discussion_path(self.post)))["body"]
		self.assertIn("Yes: 40%", poll_body)
		self.assertIn("No: 33%", poll_body)

		frappe.db.set_value("GP User Profile", {"user": self.member.name}, "enabled", 0)
		frappe.db.set_value(
			"GP Discussion",
			self.post.name,
			{
				"title": '<script>alert("title")</script>',
				"content": (
					'<meta http-equiv="refresh" content="0;url=https://evil.test">'
					'<p>Updated body</p><a href="https://example.com">Link</a>'
				),
			},
		)
		frappe.db.set_value("GP Comment", self.comment.name, "deleted_at", frappe.utils.now())
		updated = self.page(discussion_path(self.post))
		updated_html = self.render(updated)
		self.assertNotIn("<script>", updated_html["head"])
		self.assertNotIn("<meta", updated.discussion.content)
		self.assertIn('rel="ugc nofollow noopener noreferrer"', updated.discussion.content)
		self.assertEqual(updated.discussion.author_name, "Unknown")
		self.assertNotIn("None", updated_html["body"])
		self.assertNotIn(self.member.name, updated_html["body"])
		self.assertIn("Updated body", updated_html["body"])
		self.assertNotIn("Public reply", updated_html["body"])
		self.assertIn("This message is deleted.", updated_html["body"])

	def test_share_images_gate_visibility_invalidate_on_edits_and_handle_font_fallback(self):
		url_before = self.page(discussion_path(self.post)).image_url
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			response = share_image(str(self.post.name))
			self.assertEqual(
				(
					response.mimetype,
					response.headers["Cache-Control"],
					Image.open(BytesIO(response.data)).size,
				),
				("image/png", "private, no-store", (1200, 630)),
			)
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.hidden.name))

		with (
			public_access(),
			self.as_request("/api/method/gameplan.share_cards.image", user="Guest"),
			patch("gameplan.share_cards.render_card", return_value=b"png") as render,
			patch.object(frappe.cache, "get_value", return_value=None),
			patch.object(frappe.cache, "set_value"),
		):
			share_image(str(self.post.name))
		self.assertEqual(
			(render.call_args.kwargs["author"], render.call_args.kwargs["place"]),
			(self.member.full_name, "SEO Community · SEO Space"),
		)

		frappe.db.set_value("GP Discussion", self.post.name, "content", "<p>New public content</p>")
		self.assertNotEqual(url_before, self.page(discussion_path(self.post)).image_url)
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			self.assertNotEqual(response.data, share_image(str(self.post.name)).data)

		with public_access(False), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.post.name))
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with public_access(), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
			with self.assertRaises(frappe.DoesNotExistError):
				share_image(str(self.post.name))

		for text in ("हिन्दी में चर्चा", "中文讨论", "مرحبا", "Hello 😊"):
			rendered, face = text_font(text, "Regular", 36)
			self.assertTrue(all(supports(face, char) for char in rendered))
		with patch("gameplan.share_cards.fallback_font", return_value=None):
			rendered, face = text_font("中文", "Regular", 36)
			self.assertTrue(all(supports(face, char) for char in rendered))

	def test_redirects_slugless_unicode_not_found_and_sitemap(self):
		self.assertIsNone(self.page(discussion_path(self.hidden), user=self.admin.name))
		for path in (
			discussion_path(self.hidden),
			space_path(self.hidden_space),
			discussion_path(self.post).replace(str(self.post.name) + "/", "999999999/"),
			*(discussion_path(self.post) + "?page=" + p for p in ("0", "-1", "bad", "999999999", "2")),
		):
			with self.subTest(not_found=path), self.assertRaises(frappe.DoesNotExistError):
				self.page(path)

		stale = discussion_path(self.post).replace(self.post.slug, "old-slug")
		for req, user, expected_loc in (
			(stale, "Guest", discussion_path(self.post)),
			(
				stale + "?draft=comment&fromSearch=1",
				self.member.name,
				discussion_path(self.post) + "?draft=comment&fromSearch=1",
			),
			(stale + "?fromSearch=1", "Guest", discussion_path(self.post) + "?fromSearch=1"),
		):
			with self.subTest(redirect=req), self.assertRaises(frappe.Redirect) as redirect:
				self.page(req, user=user)
			self.assertEqual(
				(redirect.exception.http_status_code, frappe.flags.redirect_location), (301, expected_loc)
			)

		community = create_community("Café", visibility=VISIBILITY_GENERAL)
		uni_space = create_space("International", community, visibility=VISIBILITY_PUBLIC)
		uni_path = discussion_path(create_discussion("An international discussion", uni_space))
		self.assertIn("caf%C3%A9", uni_path)
		self.assertEqual(self.page(uni_path).path, uni_path)

		slugless = create_discussion("你好 🌟", self.space)
		self.assertFalse(slugless.slug)
		slugless_path = discussion_path(slugless)
		self.assertTrue(slugless_path.endswith(f"/discussion/{slugless.name}"))
		for req_path in (slugless_path, slugless_path + "/"):
			self.assertEqual(self.page(req_path).path, slugless_path)
		frappe.db.set_value("GP Discussion", slugless.name, "slug", None)
		self.assertEqual(self.page(slugless_path).path, slugless_path)

		# Sitemap permissions, session isolation, splitting, slugless inclusion, and live revocation.
		session, form_dict, snapshot = (
			frappe.local.session,
			frappe.local.form_dict,
			dict(frappe.local.session),
		)
		urls = [link.loc for link in self.sitemap(section="discussions", page="1").links]
		self.assertTrue(any(discussion_path(self.post) in u for u in urls))
		self.assertIn(frappe.utils.get_url(slugless_path), urls)
		self.assertFalse(any(discussion_path(self.hidden) in u for u in urls))
		self.assertEqual((frappe.session.user, dict(session)), ("Administrator", snapshot))
		self.assertIs(frappe.local.session, session)
		self.assertIs(frappe.local.form_dict, form_dict)

		with patch.object(public_sitemap, "SITEMAP_SIZE", 1):
			self.assertTrue(any("section=discussions" in u for u in self.sitemap().sitemaps))
		with public_access(False):
			disabled = public_sitemap.get_context(frappe._dict())
		self.assertEqual((disabled.links, disabled.sitemaps), ([], []))

		self.space.archive()
		with self.assertRaises(frappe.DoesNotExistError):
			self.page(discussion_path(self.post))
		self.assertFalse(
			any(
				discussion_path(self.post) in link.loc
				for link in self.sitemap(section="discussions", page="1").links
			)
		)
		self.space.unarchive()

		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		uni_space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.DoesNotExistError):
			self.page(discussion_path(self.post))
		with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
			empty = self.sitemap(section="discussions", page="1")
		self.assertEqual(empty.links, [])
		for call in sql.call_args_list:
			self.assertNotRegex(str(call.args[0]), r"\bIN\s*\(\s*\)")
		with self.assertRaises(frappe.DoesNotExistError):
			self.sitemap(section="discussions", page="2")

	def test_reply_and_poll_pagination_direct_links_and_embedded_polls(self):
		later_comment = create_comment(self.post, content="<p>Later reply</p>")
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			first, second = (
				self.page(discussion_path(self.post)),
				self.page(discussion_path(self.post) + "?page=2"),
			)
			self.assertIn("Page 1", self.render(first)["body"])
			self.assertEqual(
				(first.next, second.previous, second.comments[0].content),
				(discussion_path(self.post) + "?page=2", discussion_path(self.post), "<p>Later reply</p>"),
			)
			self.assertIn("?page=2", second.url)
			with self.assertRaises(frappe.Redirect) as redirect:
				self.page(discussion_path(self.post) + f"?comment={later_comment.name}")
			self.assertEqual(
				(redirect.exception.http_status_code, frappe.flags.redirect_location),
				(302, discussion_path(self.post) + f"?page=2&comment={later_comment.name}"),
			)
			self.assertEqual(
				self.page(
					discussion_path(self.post) + f"?comment={later_comment.name}", user=self.member.name
				).page,
				1,
			)

		poll_post = create_discussion("Polls thread", self.space, owner=self.member)
		opening = create_poll("Opening question", poll_post)
		frappe.db.set_value("GP Poll", opening.name, "opening_post", 1)
		create_poll("First thread question", poll_post)
		later_poll = create_poll("Later thread question", poll_post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			p1, p2 = self.page(discussion_path(poll_post)), self.page(discussion_path(poll_post) + "?page=2")
			self.assertEqual(self.page(discussion_path(poll_post) + f"?poll={opening.name}").page, 1)
			with self.assertRaises(frappe.Redirect):
				self.page(discussion_path(poll_post) + f"?poll={later_poll.name}")
		self.assertEqual([p.title for p in p1.polls], ["Opening question", "First thread question"])
		self.assertEqual((p2.comments, [p.title for p in p2.polls]), ([], ["Later thread question"]))
		self.assertTrue(p1.next)
		self.assertIn("Later thread question", self.render(p2)["body"])
		self.assertIn("Yes", self.render(p2)["body"])
		self.assertEqual(
			frappe.flags.redirect_location, discussion_path(poll_post) + f"?page=2&poll={later_poll.name}"
		)

		emb_post = create_discussion("Embedded poll thread", self.space, owner=self.member)
		create_comment(emb_post, content="<p>First</p>")
		draft = escape(
			frappe.as_json(
				{"title": "Later embedded question", "options": [{"title": "Yes"}, {"title": "No"}]}
			),
			quote=True,
		)
		emb_comment = create_comment(
			emb_post, content=f'<p>Later reply</p><div data-type="poll" data-poll-draft="{draft}"></div>'
		)
		emb_poll = frappe.db.get_value("GP Poll", {"comment": emb_comment.name})
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			self.assertEqual(self.page(discussion_path(emb_post)).polls, [])
			self.assertEqual(
				[str(p.name) for p in self.page(discussion_path(emb_post) + "?page=2").polls], [str(emb_poll)]
			)
			with self.assertRaises(frappe.Redirect):
				self.page(discussion_path(emb_post) + f"?poll={emb_poll}")
			self.assertEqual(
				frappe.flags.redirect_location, discussion_path(emb_post) + f"?page=2&poll={emb_poll}"
			)
			frappe.db.set_value("GP Comment", emb_comment.name, "deleted_at", frappe.utils.now())
			self.assertEqual(self.page(discussion_path(emb_post) + "?page=2").polls, [])
