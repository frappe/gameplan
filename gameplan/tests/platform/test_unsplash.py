# Copyright (c) 2026, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

"""The Unsplash proxy's contract with the picker that calls it.

Nothing here touches the network: every test stubs `requests.get`, because a
suite that reaches api.unsplash.com fails on an offline CI box, spends a real
rate limit, and needs a real key to be meaningful.

What is worth pinning down is the shape of each answer — a guest is refused, an
unconfigured site says so instead of raising, a search returns only our trimmed
fields, and an upstream failure arrives as a sentence rather than a traceback.
"""

from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import UnitTestCase, set_user

from gameplan.tests.base import GameplanTestCase
from gameplan.unsplash import (
	CACHE_PREFIX,
	CONFIG_KEY,
	NOT_CONFIGURED_MESSAGE,
	search_photos,
	track_download,
)

DOWNLOAD_LOCATION = "https://api.unsplash.com/photos/abc123/download?ixid=xyz"

# One result, as Unsplash actually returns it: far more fields than the picker
# uses, which is the point — the proxy must hand back only the trimmed subset.
PHOTO_PAYLOAD = {
	"id": "abc123",
	"created_at": "2026-01-01T00:00:00Z",
	"width": 4000,
	"height": 3000,
	"color": "#262626",
	"blur_hash": "LKO2?U%2Tw=w]~RBVZRi};RPxuwH",
	"alt_description": "  a desk by a window  ",
	"description": None,
	"urls": {
		"raw": "https://images.unsplash.com/photo-abc123",
		"full": "https://images.unsplash.com/photo-abc123?q=85",
		"regular": "https://images.unsplash.com/photo-abc123?w=1080",
		"small": "https://images.unsplash.com/photo-abc123?w=400",
		"thumb": "https://images.unsplash.com/photo-abc123?w=200",
	},
	"links": {
		"self": "https://api.unsplash.com/photos/abc123",
		"html": "https://unsplash.com/photos/abc123",
		"download": "https://unsplash.com/photos/abc123/download",
		"download_location": DOWNLOAD_LOCATION,
	},
	"user": {
		"id": "u1",
		"username": "aphotographer",
		"name": "A Photographer",
		"links": {"html": "https://unsplash.com/@aphotographer"},
	},
}

SEARCH_PAYLOAD = {"total": 137, "total_pages": 14, "results": [PHOTO_PAYLOAD]}


def make_response(status_code=200, json_body=None, headers=None):
	response = MagicMock()
	response.status_code = status_code
	response.headers = headers or {}
	response.json.return_value = json_body if json_body is not None else {}
	return response


class TestUnsplashProxy(UnitTestCase):
	"""Runs without the database: the proxy reads only the session user, the site config
	and the cache."""

	def setUp(self):
		super().setUp()
		# The proxy caches a search for an hour, so without this a query would be
		# answered from a *previous* test's stub and the assertions below would
		# pass without the stub under test ever being called.
		self.clear_cache()
		self.addCleanup(self.clear_cache)
		# Any signed-in user may search; only Guest is refused.
		self.enterContext(set_user("Administrator"))

	def clear_cache(self):
		frappe.cache.delete_keys(CACHE_PREFIX)

	def configured(self, key="test-access-key"):
		"""Put an access key in the site config for one test."""
		patcher = patch.dict(frappe.conf, {CONFIG_KEY: key})
		self.addCleanup(patcher.stop)
		patcher.start()

	def stub_request(self, *responses):
		"""Replace the outbound HTTP call. Returns the mock, for call assertions."""
		patcher = patch("gameplan.unsplash.requests.get", side_effect=list(responses))
		self.addCleanup(patcher.stop)
		return patcher.start()

	def test_nothing_reaches_unsplash_for_a_guest_a_missing_key_or_a_bad_argument(self):
		get = self.stub_request()

		# A site that never set this up should see an explanation, not a traceback.
		with patch.dict(frappe.conf):
			frappe.conf.pop(CONFIG_KEY, None)
			result = search_photos(query="desk")
		self.assertFalse(result["configured"])
		self.assertEqual(result["photos"], [])
		self.assertEqual(result["message"], NOT_CONFIGURED_MESSAGE)
		self.assertIn(CONFIG_KEY, result["message"])

		# "0" and "false" are strings out of `site_config.json`, and both are truthy in
		# plain Python: a key that is not a key must not be sent.
		for value in ("", "   ", "0", "false", 0, False, None):
			with self.subTest(key=value), patch.dict(frappe.conf, {CONFIG_KEY: value}):
				self.assertFalse(search_photos(query="desk")["configured"])

		self.configured()
		# The key is ours, so an anonymous visitor may not spend it.
		with set_user("Guest"):
			with self.assertRaises(frappe.PermissionError):
				search_photos(query="desk")
			with self.assertRaises(frappe.PermissionError):
				track_download(download_location=DOWNLOAD_LOCATION)

		# With neither a query nor a topic the answer is only `configured`, which costs nothing.
		self.assertEqual(
			search_photos(query="   "),
			{"configured": True, "photos": [], "total": 0, "query": "", "topic": ""},
		)
		# The topic slug lands in the request path, so an arbitrary one is not passed on.
		with self.assertRaises(frappe.ValidationError):
			search_photos(topic="../../users/someone")
		# Otherwise download tracking would make the server call any URL with our key.
		for url in ("https://evil.example.com/steal", "http://api.unsplash.com/x", "", None):
			with self.subTest(url=url), self.assertRaises(frappe.ValidationError):
				track_download(download_location=url)

		get.assert_not_called()

	def test_a_search_returns_only_the_trimmed_fields_and_sends_the_key_in_a_header(self):
		self.configured()
		get = self.stub_request(make_response(json_body=SEARCH_PAYLOAD))

		result = search_photos(query="desk", per_page=5)

		self.assertTrue(result["configured"])
		self.assertEqual(result["total"], 137)
		self.assertEqual(
			result["photos"],
			[
				{
					"id": "abc123",
					"width": 4000,
					"height": 3000,
					"thumb_url": "https://images.unsplash.com/photo-abc123?w=400",
					"url": "https://images.unsplash.com/photo-abc123?w=1080",
					"alt": "a desk by a window",
					"photographer_name": "A Photographer",
					"photographer_url": (
						"https://unsplash.com/@aphotographer?utm_source=gameplan&utm_medium=referral"
					),
					"photo_url": (
						"https://unsplash.com/photos/abc123?utm_source=gameplan&utm_medium=referral"
					),
					"download_location": DOWNLOAD_LOCATION,
				}
			],
		)
		# The key travels in the header, never in a query parameter that could end up in
		# a proxy log or a browser-visible URL.
		_, kwargs = get.call_args
		self.assertEqual(kwargs["headers"]["Authorization"], "Client-ID test-access-key")
		self.assertEqual(kwargs["params"], {"query": "desk", "page": 1, "per_page": 5})

		get = self.stub_request(make_response(json_body={"url": "https://example.com/x"}))
		self.assertEqual(
			track_download(download_location=DOWNLOAD_LOCATION), {"configured": True, "tracked": True}
		)
		self.assertEqual(get.call_args.args[0], DOWNLOAD_LOCATION)

	def test_topics_browse_their_own_endpoints_and_a_query_wins_over_a_topic(self):
		self.configured()
		get = self.stub_request(
			make_response(json_body=[PHOTO_PAYLOAD]),
			make_response(json_body=[PHOTO_PAYLOAD]),
			make_response(json_body=SEARCH_PAYLOAD),
		)

		# `featured` is not a topic of Unsplash's: it is the editorial feed.
		featured = search_photos(topic="featured", per_page=5)
		self.assertEqual((featured["topic"], featured["query"]), ("featured", ""))
		# A browse answers with a bare list, so the count comes from its length.
		self.assertEqual(featured["total"], 1)
		self.assertEqual(featured["photos"][0]["id"], "abc123")
		self.assertEqual(get.call_args.args[0], "https://api.unsplash.com/photos")
		self.assertEqual(get.call_args.kwargs["params"], {"page": 1, "per_page": 5})

		self.assertEqual(search_photos(topic="Nature")["topic"], "nature")
		self.assertEqual(get.call_args.args[0], "https://api.unsplash.com/topics/nature/photos")

		# Typing is the more specific intent, and the chips clear on it anyway.
		typed = search_photos(query="desk", topic="nature")
		self.assertEqual((typed["query"], typed["topic"]), ("desk", ""))
		self.assertEqual(get.call_args.args[0], "https://api.unsplash.com/search/photos")

	def test_a_repeated_query_is_served_from_cache_apart_from_topics(self):
		"""A demo key allows 50 requests an hour; a debounced search box would spend it."""
		self.configured()
		get = self.stub_request(
			make_response(json_body=SEARCH_PAYLOAD), make_response(json_body=[PHOTO_PAYLOAD])
		)

		first = search_photos(query="Desk")
		self.assertEqual(search_photos(query="desk"), first)
		# Both go through one cache key, so a topic must not collide with a query.
		self.assertEqual(search_photos(topic="nature")["total"], 1)
		self.assertEqual(first["total"], 137)
		self.assertEqual(get.call_count, 2)

	def test_an_upstream_failure_arrives_as_a_readable_message(self):
		self.configured()
		for response, expected in (
			(make_response(status_code=500), ("500", "Unsplash")),
			(make_response(status_code=401), (CONFIG_KEY,)),
			# Unsplash reports a spent quota as a 403, which reads as "forbidden" unless
			# the remaining-count header is looked at.
			(make_response(status_code=403, headers={"X-Ratelimit-Remaining": "0"}), ("rate limit",)),
			(requests.Timeout(), ("too long",)),
		):
			with self.subTest(expected=expected):
				self.clear_cache()
				self.stub_request(response)
				with self.assertRaises(frappe.ValidationError) as caught:
					search_photos(query="desk")
				for text in expected:
					self.assertIn(text, str(caught.exception))


class TestUnsplashCoverImage(GameplanTestCase):
	"""Whether the profile can hold an Unsplash URL at all.

	The picker hotlinks: it writes `https://images.unsplash.com/...` straight into
	`cover_image` instead of downloading the photo into a Frappe File. That only
	works because `cover_image` is an `Attach Image`, which is a plain text column
	with no local-path rule — and the whole approach collapses quietly if that
	ever stops being true, so it is asserted rather than assumed.
	"""

	def test_the_owner_can_store_a_remote_cover_url(self):
		url = "https://images.unsplash.com/photo-abc123?w=1080"

		with self.as_user(self.member.name):
			profile = frappe.get_doc("GP User Profile", {"user": self.member.name})
			profile.cover_image = url
			profile.save()

		profile.reload()
		self.assertEqual(profile.cover_image, url)
