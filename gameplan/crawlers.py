# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""Detect search-engine and link-preview crawlers so browsers skip pre-rendered public HTML."""

import re

import frappe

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
	if user_agent is None:
		request = getattr(frappe.local, "request", None)
		user_agent = request.headers.get("User-Agent", "") if request else ""
	return not user_agent or bool(CRAWLER_PATTERN.search(user_agent))
