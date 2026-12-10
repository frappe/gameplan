# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Tell search engine and link preview crawlers apart from people.

Public pages render their content as plain HTML for crawlers. A person's browser
starts the app instead, so it must not get that HTML: it shows unstyled for a moment
before the app replaces it.

Both get the same content, so a wrong guess costs a person one unstyled flash, or a
crawler one page without HTML. It never exposes anything.
"""

import re

import frappe

# Named crawlers first, then the words most other crawlers put in their User-Agent.
CRAWLER_PATTERN = re.compile(
	r"googlebot|google-inspectiontool|googleother|adsbot-google|mediapartners-google"
	r"|bingbot|bingpreview|msnbot|duckduckbot|yandexbot|baiduspider|slurp|applebot|petalbot"
	r"|facebookexternalhit|facebookcatalog|meta-externalagent|twitterbot|linkedinbot"
	r"|slackbot|discordbot|telegrambot|whatsapp|skypeuripreview|redditbot|pinterestbot"
	r"|embedly|quora link preview|vkshare|w3c_validator|ia_archiver|archive\.org_bot"
	r"|gptbot|chatgpt-user|oai-searchbot|claudebot|claude-user|perplexitybot|ccbot"
	r"|\bbot\b|bot/|crawl|spider|lighthouse",
	re.IGNORECASE,
)


def is_crawler(user_agent: str | None = None) -> bool:
	"""Whether the current request comes from a crawler rather than a person's browser.

	A request with no User-Agent is a script, not a browser, so it gets the HTML.
	"""
	if user_agent is None:
		request = getattr(frappe.local, "request", None)
		user_agent = request.headers.get("User-Agent", "") if request else ""
	return not user_agent or bool(CRAWLER_PATTERN.search(user_agent))
