# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from gameplan.crawlers import is_crawler
from gameplan.public_seo import discussion_path
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_space, public_access
from gameplan.visibility import VISIBILITY_GENERAL, VISIBILITY_PUBLIC
from gameplan.www import g

BROWSERS = [
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/131.0.0.0 Safari/537.36",
	"Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
	"Version/18.1 Safari/605.1.15",
	"Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
	"Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
	"Version/18.1 Mobile/15E148 Safari/604.1",
	"Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) "
	"SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36",
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
]

CRAWLERS = [
	"Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
	"Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) "
	"Chrome/131.0.6778.69 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
	"Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
	"DuckDuckBot/1.1; (+http://duckduckgo.com/duckduckbot.html)",
	"facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
	"Twitterbot/1.0",
	"Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
	"Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
	"WhatsApp/2.23.20.0",
	"Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
]


class TestCrawlerDetection(GameplanTestCase):
	def test_browsers_are_people(self):
		for user_agent in BROWSERS:
			with self.subTest(user_agent=user_agent):
				self.assertFalse(is_crawler(user_agent))

	def test_crawlers_and_scripts_are_crawlers(self):
		for user_agent in [*CRAWLERS, ""]:
			with self.subTest(user_agent=user_agent):
				self.assertTrue(is_crawler(user_agent))


class TestPublicPageBody(GameplanTestCase):
	"""Crawlers get the public page as HTML. A browser gets only the app, so it never flashes."""

	def setUp(self):
		super().setUp()
		community = create_community("Crawler Community", visibility=VISIBILITY_GENERAL)
		space = create_space("Crawler Space", community, visibility=VISIBILITY_PUBLIC)
		self.path = discussion_path(create_discussion("Crawler thread", space, owner=self.member))
		general = create_space("Crawler Team Space", community, visibility=VISIBILITY_GENERAL)
		self.private_path = discussion_path(create_discussion("Team thread", general, owner=self.member))

	def context(self, user_agent, path=None):
		headers = {}
		with (
			public_access(),
			self.as_request(path or self.path, headers={"User-Agent": user_agent}, response_headers=headers),
			patch.object(frappe.db, "commit"),
		):
			return g.get_context(), headers

	def test_crawler_gets_the_page_body(self):
		context, headers = self.context(CRAWLERS[0])
		self.assertTrue(context.render_public_body)
		self.assertEqual(headers["Vary"], "User-Agent")

	def test_browser_gets_only_the_app_and_the_page_metadata(self):
		context, headers = self.context(BROWSERS[0])
		self.assertFalse(context.render_public_body)
		self.assertEqual(context.seo.discussion.title, "Crawler thread")
		self.assertEqual(headers["Vary"], "User-Agent")

	def test_a_private_link_answers_404_but_still_starts_the_app(self):
		# The app sends the visitor to Log in and back; crawlers see the 404 and drop the URL.
		context, _headers = self.context(BROWSERS[0], self.private_path)
		self.assertEqual(context.http_status_code, 404)
		self.assertIsNone(context.seo)
		self.assertFalse(context.render_public_body)
