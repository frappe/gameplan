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
from gameplan.tests import fixtures as fx
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import public_access
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS, VISIBILITY_PUBLIC
from gameplan.www import g
from gameplan.www import gameplan_sitemap as public_sitemap

BROWSERS = (
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
	"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15",
	"Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
	"Mozilla/5.0 (iPhone; CPU iPhone OS 18_1) AppleWebKit/605.1.15 Version/18.1 Mobile Safari/604.1",
	"Mozilla/5.0 (Linux; Android 14; SM-S918B) SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36",
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
)
CRAWLERS = (
	"Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
	"Mozilla/5.0 (Linux; Android 6.0.1) Chrome/131.0 Mobile Safari/537.36 (compatible; Googlebot/2.1)",
	"Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
	"DuckDuckBot/1.1; (+http://duckduckgo.com/duckduckbot.html)",
	"facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
	"Twitterbot/1.0",
	"Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
	"Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
	"WhatsApp/2.23.20.0",
	"Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)",
	"",
)


class TestPublicSEO(GameplanTestCase):
	def setUp(self):
		super().setUp()
		self.community = fx.create_community("SEO Community", visibility=VISIBILITY_GENERAL)
		self.space = fx.create_space("SEO Space", self.community, visibility=VISIBILITY_PUBLIC)
		self.post = fx.create_discussion(
			"Public SEO title", self.space, content="<p>Public <b>body</b>.</p>", owner=self.member
		)
		self.comment = fx.create_comment(self.post, content="<p>Public reply</p>", owner=self.second_member)
		self.hidden_space = fx.create_space("Secret Space", self.community)
		self.hidden = fx.create_discussion("Secret title", self.hidden_space, content="Secret body")

	def page(self, path, user="Guest"):
		with public_access(), self.as_request(path, user=user):
			return get_public_page()

	def sitemap(self, **params):
		with public_access(), patch.object(frappe.local, "form_dict", frappe._dict(params)):
			return public_sitemap.get_context(frappe._dict())

	def render(self, seo):
		return {
			p: frappe.render_template(f"gameplan/templates/public/{p}.html", {"seo": seo})
			for p in ("head", "body")
		}

	def test_crawler_detection_body_gating_html_metadata_excerpts_polls_and_sanitization(self):
		for ua in BROWSERS:
			self.assertFalse(is_crawler(ua), ua)
		for ua in CRAWLERS:
			self.assertTrue(is_crawler(ua), ua)

		def g_ctx(ua, path):
			hdr = {}
			with (
				public_access(),
				self.as_request(path, headers={"User-Agent": ua}, response_headers=hdr),
				patch.object(frappe.db, "commit"),
			):
				return g.get_context(), hdr

		c_ctx, c_hdr = g_ctx(CRAWLERS[0], discussion_path(self.post))
		b_ctx, b_hdr = g_ctx(BROWSERS[0], discussion_path(self.post))
		p_ctx, _ = g_ctx(BROWSERS[0], discussion_path(self.hidden))
		self.assertEqual((c_ctx.render_public_body, c_hdr["Vary"]), (True, "User-Agent"))
		self.assertEqual(
			(b_ctx.render_public_body, b_ctx.seo.discussion.title, b_hdr["Vary"]),
			(False, "Public SEO title", "User-Agent"),
		)
		self.assertEqual((p_ctx.http_status_code, p_ctx.seo, p_ctx.render_public_body), (404, None, False))

		html = self.render(self.page(discussion_path(self.post)))
		for s in (
			"Public SEO title",
			'rel="canonical"',
			'property="og:description"',
			'property="og:image"',
			'name="twitter:card"',
		):
			self.assertIn(s, html["head"])
		for s in (
			"Public <b>body</b>",
			"Public reply",
			self.member.full_name,
			self.second_member.full_name,
			frappe.utils.format_date(self.post.creation, "d MMMM yyyy"),
		):
			self.assertIn(s, html["body"])
		self.assertNotIn("Page 1", html["body"])
		for secret in (self.member.name, self.second_member.name, "Secret"):
			self.assertNotIn(secret, html["head"] + html["body"])

		sp = self.page(space_path(self.space))
		sp_html = self.render(sp)
		self.assertIn("<h1>SEO Space</h1>", sp_html["body"])
		self.assertIn("<title>SEO Space — Gameplan</title>", sp_html["head"])
		self.assertEqual(sp.description, "Discussions in SEO Space.")
		self.assertIn('property="og:description" content="Discussions in SEO Space."', sp_html["head"])
		frappe.db.set_value("GP Project", self.space.name, "description", "<p>Where we talk SEO.</p>")
		self.assertEqual(self.page(space_path(self.space)).description, "Where we talk SEO.")

		comm_path = f"/g/community/{self.community.name}/discussions"
		cp = self.page(comm_path)
		self.assertEqual(cp.description, "Discussions in SEO Community.")
		self.assertIn("<h1>SEO Community</h1>", self.render(cp)["body"])
		for path in (comm_path, space_path(self.space)):
			rows = self.page(path).rows
			self.assertIn(discussion_path(self.post), [r.path for r in rows])
			self.assertNotIn(self.hidden.title, [r.title for r in rows])

		landing = self.page("/g")
		l_body = self.render(landing)["body"]
		self.assertIn("<h1>All discussions</h1>", l_body)
		self.assertIn("Public SEO title", l_body)
		self.assertNotIn("Secret title", l_body)
		self.assertEqual(landing.description, "Public discussions on Gameplan.")

		words = " ".join(f"word{i}" for i in range(60))
		fx.create_discussion("Long post", self.space, content=f"<p>{words}</p>")
		excerpt = next(r.excerpt for r in self.page(space_path(self.space)).rows if r.title == "Long post")
		self.assertTrue(
			len(excerpt) <= 160 and excerpt.endswith("…") and excerpt[:-1].rsplit(" ", 1)[1] in words.split()
		)
		self.assertNotIn("…", self.page(discussion_path(self.post)).description)

		poll = fx.create_poll("Rounded question", self.post)
		frappe.db.set_value("GP Poll Option", poll.options[0].name, "percentage", 40.0)
		frappe.db.set_value("GP Poll Option", poll.options[1].name, "percentage", 33.33)
		poll_body = self.render(self.page(discussion_path(self.post)))["body"]
		self.assertTrue("Yes: 40%" in poll_body and "No: 33%" in poll_body)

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
		upd = self.page(discussion_path(self.post))
		upd_html = self.render(upd)
		self.assertNotIn("<script>", upd_html["head"])
		self.assertNotIn("<meta", upd.discussion.content)
		self.assertIn('rel="ugc nofollow noopener noreferrer"', upd.discussion.content)
		self.assertEqual(upd.discussion.author_name, "Unknown")
		for bad in ("None", self.member.name, "Public reply"):
			self.assertNotIn(bad, upd_html["body"])
		for good in ("Updated body", "This message is deleted."):
			self.assertIn(good, upd_html["body"])

	def test_share_images_gate_visibility_invalidate_on_edits_and_handle_font_fallback(self):
		def fetch_card(name, on=True):
			with public_access(on), self.as_request("/api/method/gameplan.share_cards.image", user="Guest"):
				return share_image(str(name))

		url_before = self.page(discussion_path(self.post)).image_url
		resp = fetch_card(self.post.name)
		self.assertEqual(
			(resp.mimetype, resp.headers["Cache-Control"], Image.open(BytesIO(resp.data)).size),
			("image/png", "private, no-store", (1200, 630)),
		)
		with self.assertRaises(frappe.DoesNotExistError):
			fetch_card(self.hidden.name)
		with (
			patch("gameplan.share_cards.render_card", return_value=b"png") as render,
			patch.object(frappe.cache, "get_value", return_value=None),
			patch.object(frappe.cache, "set_value"),
		):
			fetch_card(self.post.name)
		self.assertEqual(
			(render.call_args.kwargs["author"], render.call_args.kwargs["place"]),
			(self.member.full_name, "SEO Community · SEO Space"),
		)

		frappe.db.set_value("GP Discussion", self.post.name, "content", "<p>New public content</p>")
		self.assertNotEqual(url_before, self.page(discussion_path(self.post)).image_url)
		self.assertNotEqual(resp.data, fetch_card(self.post.name).data)
		with self.assertRaises(frappe.DoesNotExistError):
			fetch_card(self.post.name, on=False)
		self.space.set_visibility(VISIBILITY_MEMBER_ACCESS)
		with self.assertRaises(frappe.DoesNotExistError):
			fetch_card(self.post.name)

		for text in ("हिन्दी में चर्चा", "中文讨论", "مرحبا", "Hello 😊"):
			rendered, face = text_font(text, "Regular", 36)
			self.assertTrue(all(supports(face, c) for c in rendered))
		with patch("gameplan.share_cards.fallback_font", return_value=None):
			rendered, face = text_font("中文", "Regular", 36)
			self.assertTrue(all(supports(face, c) for c in rendered))

	def test_redirects_slugless_unicode_not_found_and_sitemap(self):
		self.assertIsNone(self.page(discussion_path(self.hidden), user=self.admin.name))
		for path in (
			discussion_path(self.hidden),
			space_path(self.hidden_space),
			discussion_path(self.post).replace(f"{self.post.name}/", "999999999/"),
			*(f"{discussion_path(self.post)}?page={p}" for p in ("0", "-1", "bad", "999999999", "2")),
		):
			with self.subTest(not_found=path), self.assertRaises(frappe.DoesNotExistError):
				self.page(path)
		stale = discussion_path(self.post).replace(self.post.slug, "old-slug")
		for req, user, exp in (
			(stale, "Guest", discussion_path(self.post)),
			(
				stale + "?draft=comment&fromSearch=1",
				self.member.name,
				discussion_path(self.post) + "?draft=comment&fromSearch=1",
			),
			(stale + "?fromSearch=1", "Guest", discussion_path(self.post) + "?fromSearch=1"),
		):
			with self.subTest(redirect=req), self.assertRaises(frappe.Redirect) as red:
				self.page(req, user=user)
			self.assertEqual((red.exception.http_status_code, frappe.flags.redirect_location), (301, exp))

		uni_comm = fx.create_community("Café", visibility=VISIBILITY_GENERAL)
		uni_space = fx.create_space("International", uni_comm, visibility=VISIBILITY_PUBLIC)
		uni_path = discussion_path(fx.create_discussion("An international discussion", uni_space))
		self.assertIn("caf%C3%A9", uni_path)
		self.assertEqual(self.page(uni_path).path, uni_path)

		slugless = fx.create_discussion("你好 🌟", self.space)
		slugless_path = discussion_path(slugless)
		self.assertFalse(slugless.slug)
		self.assertTrue(slugless_path.endswith(f"/discussion/{slugless.name}"))
		for req_path in (slugless_path, slugless_path + "/"):
			self.assertEqual(self.page(req_path).path, slugless_path)
		frappe.db.set_value("GP Discussion", slugless.name, "slug", None)
		self.assertEqual(self.page(slugless_path).path, slugless_path)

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
			dis = public_sitemap.get_context(frappe._dict())
		self.assertEqual((dis.links, dis.sitemaps), ([], []))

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
			self.assertEqual(self.sitemap(section="discussions", page="1").links, [])
		for call in sql.call_args_list:
			self.assertNotRegex(str(call.args[0]), r"\bIN\s*\(\s*\)")
		with self.assertRaises(frappe.DoesNotExistError):
			self.sitemap(section="discussions", page="2")

	def test_reply_and_poll_pagination_direct_links_and_embedded_polls(self):
		later_comment = fx.create_comment(self.post, content="<p>Later reply</p>")
		post_path = discussion_path(self.post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			p1, p2 = self.page(post_path), self.page(post_path + "?page=2")
			self.assertIn("Page 1", self.render(p1)["body"])
			self.assertEqual(
				(p1.next, p2.previous, p2.comments[0].content),
				(post_path + "?page=2", post_path, "<p>Later reply</p>"),
			)
			self.assertIn("?page=2", p2.url)
			with self.assertRaises(frappe.Redirect) as red:
				self.page(f"{post_path}?comment={later_comment.name}")
			self.assertEqual(
				(red.exception.http_status_code, frappe.flags.redirect_location),
				(302, f"{post_path}?page=2&comment={later_comment.name}"),
			)
			self.assertEqual(
				self.page(f"{post_path}?comment={later_comment.name}", user=self.member.name).page, 1
			)

		poll_post = fx.create_discussion("Polls thread", self.space, owner=self.member)
		opening = fx.create_poll("Opening question", poll_post)
		frappe.db.set_value("GP Poll", opening.name, "opening_post", 1)
		fx.create_poll("First thread question", poll_post)
		later_poll = fx.create_poll("Later thread question", poll_post)
		pp = discussion_path(poll_post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			p1, p2 = self.page(pp), self.page(pp + "?page=2")
			self.assertEqual(self.page(f"{pp}?poll={opening.name}").page, 1)
			with self.assertRaises(frappe.Redirect):
				self.page(f"{pp}?poll={later_poll.name}")
		self.assertEqual(
			([p.title for p in p1.polls], p2.comments, [p.title for p in p2.polls]),
			(["Opening question", "First thread question"], [], ["Later thread question"]),
		)
		self.assertTrue(
			p1.next
			and "Later thread question" in self.render(p2)["body"]
			and "Yes" in self.render(p2)["body"]
		)
		self.assertEqual(frappe.flags.redirect_location, f"{pp}?page=2&poll={later_poll.name}")

		emb_post = fx.create_discussion("Embedded poll thread", self.space, owner=self.member)
		fx.create_comment(emb_post, content="<p>First</p>")
		draft = escape(
			frappe.as_json(
				{"title": "Later embedded question", "options": [{"title": "Yes"}, {"title": "No"}]}
			),
			quote=True,
		)
		emb_c = fx.create_comment(
			emb_post, content=f'<p>Later reply</p><div data-type="poll" data-poll-draft="{draft}"></div>'
		)
		emb_poll = frappe.db.get_value("GP Poll", {"comment": emb_c.name})
		ep = discussion_path(emb_post)
		with patch("gameplan.public_seo.PAGE_SIZE", 1):
			self.assertEqual(self.page(ep).polls, [])
			self.assertEqual([str(p.name) for p in self.page(ep + "?page=2").polls], [str(emb_poll)])
			with self.assertRaises(frappe.Redirect):
				self.page(f"{ep}?poll={emb_poll}")
			self.assertEqual(frappe.flags.redirect_location, f"{ep}?page=2&poll={emb_poll}")
			frappe.db.set_value("GP Comment", emb_c.name, "deleted_at", frappe.utils.now())
			self.assertEqual(self.page(ep + "?page=2").polls, [])
