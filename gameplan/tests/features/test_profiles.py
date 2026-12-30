# Copyright (c) 2022, Frappe Technologies Pvt Ltd and Contributors
# See license.txt

import json
import os

import frappe
from frappe.utils import get_fullname

from gameplan.api import disable_user, get_user_info
from gameplan.gameplan.doctype.gp_user_profile.gp_user_profile import (
	get_bento_cards,
	get_list,
	get_my_bento_cards,
	has_permission,
	reset_my_bento_cards,
	save_my_bento_cards,
)
from gameplan.gameplan.doctype.gp_user_profile.patches.bind_starter_bento_cards import (
	execute as bind_starter_bento_cards,
)
from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_community, create_discussion, create_member, create_space


def get_profile(user):
	return frappe.get_doc("GP User Profile", {"user": user})


def reset_profile(user):
	profile = get_profile(user)
	profile.set("bento_cards", [])
	profile.layout_customized = 0
	profile.image = None
	profile.cover_image = None
	profile.cover_image_position = None
	profile.bio = None
	profile.readme = None
	profile.quick_reaction_emojis = None
	profile.save(ignore_permissions=True)


def make_bento_card(card_id="intro", **values):
	return {
		"id": card_id,
		"type": "Card",
		"size": "1x1",
		"title": "Intro",
		"text": "Building async tools.",
		**values,
	}


def make_bound_card(card_id, field, **values):
	return {
		"id": card_id,
		"type": "Card",
		"size": "1x1",
		"title": field,
		"source": "field",
		"field": field,
		**values,
	}


def fill_profile(user, **values):
	"""Populate every bound profile field so the full default layout is produced."""
	profile = get_profile(user)
	profile.image = "/files/avatar.png"
	profile.cover_image = "/files/cover.png"
	profile.cover_image_position = 30
	profile.bio = "Building async tools."
	profile.readme = "<p>Long form about me.</p>"
	profile.update(values)
	profile.save(ignore_permissions=True)
	return profile


def create_custom_emoji(title="party-parrot"):
	return frappe.get_doc(
		doctype="GP Custom Emoji",
		title=title,
		image=f"/files/{title}.gif",
		keywords="party, celebrate",
	).insert()


def get_quick_reactions(user):
	return frappe.parse_json(get_profile(user).quick_reaction_emojis)


def card(cards, card_id):
	return next(card for card in cards if card["id"] == card_id)


class ProfileTestCase(GameplanTestCase):
	"""`member` owns the profile under test; `second_member` is everyone else."""

	def setUp(self):
		super().setUp()
		reset_profile(self.member.name)
		reset_profile(self.second_member.name)
		self.profile_name = get_profile(self.member.name).name

	def save_as(self, user, **values):
		with self.as_user(user):
			profile = get_profile(self.member.name)
			profile.update(values)
			profile.save()


class TestProfiles(ProfileTestCase):
	def test_only_the_owner_can_edit_a_profile(self):
		profile = get_profile(self.member.name)
		# Doc and docname both work.
		for doc in (profile, profile.name):
			self.assertTrue(has_permission(doc, ptype="write", user=self.member.name))
			self.assertFalse(has_permission(doc, ptype="write", user=self.second_member.name))
		self.assertTrue(has_permission(profile, ptype="write", user="Administrator"))
		self.assertFalse(has_permission(profile, ptype="write", user=self.admin.name))
		self.assertTrue(has_permission(profile, ptype="read", user=self.second_member.name))

		# A save by anyone else is blocked, even with ignore_permissions, and even after
		# reassigning `user` to the session user.
		for label, user, values, ignore_permissions in (
			("save", self.second_member, {"bio": "hacked"}, False),
			("ignore_permissions", self.second_member, {"bio": "hacked"}, True),
			("takeover", self.second_member, {"user": self.second_member.name, "bio": "taken"}, True),
			("Gameplan Admin", self.admin, {"bio": "edited by an admin"}, True),
			("quick reactions", self.second_member, {"quick_reaction_emojis": '["🚀"]'}, False),
		):
			with self.subTest(label), self.as_user(user):
				doc = get_profile(self.member.name)
				doc.update(values)
				with self.assertRaises(frappe.PermissionError):
					doc.save(ignore_permissions=ignore_permissions)
		self.assertEqual(frappe.db.get_value("GP User Profile", profile.name, "user"), self.member.name)
		self.assertIsNone(frappe.db.get_value("GP User Profile", profile.name, "bio"))

		with self.as_user(self.second_member), self.assertRaises(frappe.PermissionError):
			get_profile(self.member.name).set_cover_image_position(80)

		self.save_as(self.member, bio="hello, I am Member")
		self.assertEqual(get_profile(self.member.name).bio, "hello, I am Member")

		# The owner cannot hand their profile to another user either.
		with self.as_user(self.member):
			doc = get_profile(self.member.name)
			doc.user = self.second_member.name
			with self.assertRaises(frappe.CannotChangeConstantError):
				doc.save(ignore_permissions=True)

	def test_an_admin_can_still_disable_a_user(self):
		# Syncing `enabled` to the profile runs as the admin and must not trip the ownership
		# check. Assert on User: on Frappe v16 the profile re-fetches `user.enabled` from a
		# value cache that is stale until the transaction ends.
		with self.as_user(self.admin):
			disable_user(self.member.name)
		self.assertEqual(frappe.db.get_value("User", self.member.name, "enabled"), 0)


class TestBentoCards(ProfileTestCase):
	def test_the_default_layout_binds_every_populated_profile_field(self):
		fill_profile(self.member.name)

		with self.as_user(self.member):
			response = get_my_bento_cards()

		self.assertTrue(response["is_default"])
		# `cards` is the layout, default or saved. There is no separate seed list.
		self.assertNotIn("starter_cards", response)
		cards = response["cards"]
		self.assertEqual([c["id"] for c in cards], ["cover", "avatar", "full-name", "bio", "about"])
		self.assertEqual([c["field"] for c in cards], ["cover_image", "image", "full_name", "bio", "readme"])
		self.assertEqual([c["format"] for c in cards], ["image", "image", "text", "text", "html"])
		self.assertTrue(all(c["source"] == "field" for c in cards))
		# Select values are title case.
		self.assertEqual([c["type"] for c in cards], ["Card"] * 5)
		self.assertEqual([c["size"] for c in cards], ["4x1", "1x1", "1x1", "2x1", "4x2"])
		self.assertEqual([c["imageRendering"] for c in cards if c.get("image")], ["Cover", "Cover"])
		self.assertEqual(cards[0]["image"], "/files/cover.png")
		self.assertEqual(cards[0]["imagePosition"], 30)
		self.assertEqual(cards[2]["text"], get_fullname(self.member.name))
		self.assertEqual(cards[4]["text"], "<p>Long form about me.</p>")

		# Empty fields are left out: a blank bio, an empty TipTap document (which still
		# round-trips as markup) and missing images.
		profile = get_profile(self.member.name)
		profile.update({"cover_image": None, "bio": "   ", "readme": "<p></p>"})
		profile.save(ignore_permissions=True)
		with self.as_user(self.member):
			response = get_my_bento_cards()
		self.assertTrue(response["is_default"])
		self.assertEqual([c["id"] for c in response["cards"]], ["avatar", "full-name"])

		# Any member can read someone's cards.
		with self.as_user(self.second_member):
			response = get_bento_cards(self.profile_name)
		self.assertEqual(response["profile"], self.profile_name)
		self.assertTrue(response["is_default"])
		self.assertEqual([c["id"] for c in response["cards"]], ["avatar", "full-name"])
		self.assertNotIn("starter_cards", response)

	def test_a_saved_layout_stays_bound_to_the_profile(self):
		fill_profile(self.member.name)
		with self.as_user(self.member):
			self.assertFalse(get_profile(self.member.name).layout_customized)
			default_response = get_my_bento_cards()
			save_response = save_my_bento_cards(default_response["cards"])
			saved_response = get_my_bento_cards()

		self.assertFalse(save_response["is_default"])
		self.assertNotIn("starter_cards", save_response)
		profile = get_profile(self.member.name)
		self.assertTrue(profile.layout_customized)
		self.assertEqual(len(profile.bento_cards), 5)
		self.assertEqual(profile.bento_cards[0].card_id, "cover")
		self.assertTrue(all(row.source == "field" for row in profile.bento_cards))
		# A bound card never stores its value; it is resolved on every read.
		self.assertTrue(all(not row.text and not row.image for row in profile.bento_cards))

		# The two read paths must agree, so a profile looks the same after its first save.
		# The cover's position is called out: it is the field most likely to drift between
		# the two paths, because a stored row carries a copy of it.
		self.assertFalse(saved_response["is_default"])
		self.assertEqual(saved_response["cards"], default_response["cards"])
		self.assertEqual(card(saved_response["cards"], "cover")["imagePosition"], 30)

		# Saved cards follow later profile edits, and disappear with a cleared field.
		self.save_as(self.member, bio="Updated profile bio")
		with self.as_user(self.member):
			self.assertEqual(card(get_my_bento_cards()["cards"], "bio")["text"], "Updated profile bio")
		self.save_as(self.member, bio=None)
		with self.as_user(self.member):
			self.assertNotIn("bio", [c["id"] for c in get_my_bento_cards()["cards"]])

		# Even an empty layout is a customized one.
		with self.as_user(self.member):
			response = save_my_bento_cards([])
		self.assertTrue(get_profile(self.member.name).layout_customized)
		self.assertFalse(response["is_default"])
		self.assertEqual(response["cards"], [])

	def test_reset_restores_the_default_layout_and_keeps_the_profile(self):
		"""The way back out of the one-way door a first save closes."""
		fill_profile(self.member.name)
		with self.as_user(self.member):
			default_cards = get_my_bento_cards()["cards"]

			# Reset on a never-saved layout changes nothing.
			response = reset_my_bento_cards()
			self.assertTrue(response["is_default"])
			self.assertEqual(response["cards"], default_cards)
			self.assertFalse(get_profile(self.member.name).layout_customized)

			save_my_bento_cards([make_bound_card("bio", "bio", size="2x1"), make_bento_card()])
			response = reset_my_bento_cards()
			self.assertTrue(get_my_bento_cards()["is_default"])

		self.assertTrue(response["is_default"])
		self.assertEqual(response["cards"], default_cards)
		# Both halves have to go: the rows are what a read returns, the flag is what makes
		# it prefer them. Restoring a layout must not read as "clear my profile".
		profile = get_profile(self.member.name)
		self.assertEqual(profile.bento_cards, [])
		self.assertFalse(profile.layout_customized)
		self.assertEqual(profile.bio, "Building async tools.")
		self.assertEqual(profile.readme, "<p>Long form about me.</p>")
		self.assertEqual(profile.image, "/files/avatar.png")
		self.assertEqual(profile.cover_image, "/files/cover.png")
		self.assertEqual(int(profile.cover_image_position), 30)

		with self.as_user("Guest"):
			for label, call in (
				("reset", reset_my_bento_cards),
				("save", lambda: save_my_bento_cards([make_bento_card()])),
			):
				with self.subTest(label), self.assertRaises(frappe.PermissionError):
					call()

	def test_repositioning_the_cover(self):
		fill_profile(self.member.name)

		def cover_position():
			with self.as_user(self.member):
				return card(get_my_bento_cards()["cards"], "cover")["imagePosition"]

		# With no saved layout the cover's position comes from the profile field.
		with self.as_user(self.member):
			get_profile(self.member.name).set_cover_image_position(80)
			self.assertTrue(get_my_bento_cards()["is_default"])
		self.assertEqual(cover_position(), 80)
		self.assertFalse(get_profile(self.member.name).layout_customized)

		# With a saved layout, both read paths land on the same position.
		with self.as_user(self.member):
			stale_cards = get_my_bento_cards()["cards"]
			save_my_bento_cards(stale_cards)
			get_profile(self.member.name).set_cover_image_position(60)
		profile = get_profile(self.member.name)
		self.assertEqual(next(r for r in profile.bento_cards if r.field == "cover_image").image_position, 60)
		self.assertEqual(int(profile.cover_image_position), 60)
		self.assertEqual(cover_position(), 60)

		# A stale `imagePosition` in a layout draft must not revert a reposition. The
		# customize page repositions the cover the moment the control is committed, but its
		# layout draft still holds the card list from before that write, and saving the
		# layout posts the old position back. The position lives on the profile, so the
		# reposition wins.
		with self.as_user(self.member):
			get_profile(self.member.name).set_cover_image_position(70)
			response = save_my_bento_cards(stale_cards)
		self.assertEqual(card(response["cards"], "cover")["imagePosition"], 70)
		self.assertEqual(int(get_profile(self.member.name).cover_image_position), 70)
		self.assertEqual(cover_position(), 70)

		# Out-of-range values are clamped.
		with self.as_user(self.member):
			get_profile(self.member.name).set_cover_image_position(140)
		self.assertEqual(int(get_profile(self.member.name).cover_image_position), 100)

	def test_invalid_cards_are_rejected(self):
		website = {"title": "Website", "text": "Website"}
		invalid = [
			("no text or image", [make_bento_card(size="2x1", text="   ")], None),
			("split Text type", [make_bento_card(type="Text", image="/x.png")], "^Invalid card type: Text$"),
			(
				"split Image type",
				[make_bento_card(type="Image", image="/x.png")],
				"^Invalid card type: Image$",
			),
			(
				"lower-case type",
				[{"id": "intro", "type": "text", "size": "2x1"}],
				"^Invalid card type: text$",
			),
			("javascript url", [make_bento_card(url="javascript:alert(1)", **website)], None),
			("control characters in url", [make_bento_card(url="java\nscript:alert(1)", **website)], None),
			("url without host", [make_bento_card(url="https:example.com", **website)], None),
			("duplicate ids", [make_bento_card(), make_bento_card()], None),
			("unsafe id", [make_bento_card("intro card")], None),
			("too many cards", [make_bento_card(f"card-{index}") for index in range(41)], None),
			("unsupported size", [make_bento_card(size="3x3")], "^Invalid card size: 3x3$"),
			(
				"unsupported rendering",
				[make_bento_card(imageRendering="Stretch")],
				"^Invalid image rendering: Stretch$",
			),
			(
				"duplicate bound field",
				[make_bound_card("bio", "bio"), make_bound_card("bio-again", "bio")],
				"^Duplicate bound field: bio$",
			),
			("unknown bound field", [make_bound_card("email", "email")], "^Invalid bound field: email$"),
			("bound blank card", [make_bound_card("gap", "bio", type="Blank")], "type Card"),
		]
		with self.as_user(self.member):
			for label, cards, message in invalid:
				with self.subTest(label), self.assertRaisesRegex(frappe.ValidationError, message or ""):
					save_my_bento_cards(cards)
		self.assertEqual(get_profile(self.member.name).bento_cards, [])

	def test_custom_cards_are_saved_as_sent_within_limits(self):
		self.save_as(self.member, bio="b" * 280)

		with self.as_user(self.member):
			response = save_my_bento_cards(
				[
					make_bento_card(size="2x1", image="/files/intro.png"),
					make_bento_card(
						"hero",
						size="2x2",
						title="Hero",
						text=None,
						image="/files/hero.png",
						imageRendering="Fit",
						imagePosition=24,
					),
					# Image positions are clamped to the card.
					make_bento_card("top", image="/files/top.png", imagePosition=-10),
					make_bento_card("bottom", image="/files/bottom.png", imagePosition=125),
					{"id": "gap", "type": "Blank", "size": "1x2"},
					# A bound bio card keeps the full bio, while custom text is capped.
					make_bound_card("bio", "bio", size="2x1"),
					make_bento_card("note", text="c" * 280),
				]
			)

		cards = response["cards"]
		self.assertFalse(response["is_default"])
		self.assertEqual([c["id"] for c in cards], ["intro", "hero", "top", "bottom", "gap", "bio", "note"])
		profile = get_profile(self.member.name)
		self.assertEqual(profile.bento_cards[0].type, "Card")
		self.assertEqual(profile.bento_cards[0].image, "/files/intro.png")
		self.assertEqual(profile.bento_cards[1].image, "/files/hero.png")
		self.assertEqual(profile.bento_cards[1].image_rendering, "Fit")
		self.assertEqual(profile.bento_cards[1].image_position, 24)
		self.assertEqual(
			[card(cards, "top")["imagePosition"], card(cards, "bottom")["imagePosition"]], [0, 100]
		)
		self.assertEqual(
			card(cards, "gap"),
			{
				"id": "gap",
				"type": "Blank",
				"size": "1x2",
				"title": None,
				"imageRendering": "Cover",
				"imagePosition": 50,
				"source": "custom",
			},
		)
		self.assertEqual(card(cards, "bio")["text"], "b" * 280)
		self.assertEqual(card(cards, "note")["text"], "c" * 140)

		# Over HTTP the payload arrives as JSON.
		with self.as_user(self.member):
			response = save_my_bento_cards(frappe.as_json([make_bento_card()]))
		self.assertEqual([c["id"] for c in response["cards"]], ["intro"])

	def test_patch_converts_saved_starter_cards_into_bound_cards(self):
		with self.as_user(self.member):
			save_my_bento_cards(
				[
					make_bento_card("cover", image="/files/cover.png", text=None, size="4x1"),
					make_bento_card("avatar", image="/files/avatar.png", text=None),
					make_bento_card("full-name", text="Member"),
					make_bento_card("bio", text="Frozen bio copy", size="2x1"),
					make_bento_card("note", text="A custom card"),
				]
			)
			frappe.db.set_value("GP User Profile", self.profile_name, "layout_customized", 0)

			bind_starter_bento_cards()

		profile = get_profile(self.member.name)
		self.assertEqual(
			[(row.card_id, row.source, row.get("field")) for row in profile.bento_cards],
			[
				("cover", "field", "cover_image"),
				("avatar", "field", "image"),
				("full-name", "field", "full_name"),
				("bio", "field", "bio"),
				("note", "custom", None),
			],
		)
		self.assertTrue(all(not row.text and not row.image for row in profile.bento_cards[:4]))
		self.assertEqual(profile.bento_cards[4].text, "A custom card")
		self.assertTrue(profile.layout_customized)


class TestProfilePreferences(ProfileTestCase):
	def save_quick_reactions(self, user, slots):
		raw = slots if isinstance(slots, str) else frappe.as_json(slots)
		with self.as_user(user):
			profile = get_profile(user.name)
			profile.quick_reaction_emojis = raw
			profile.save()

	def test_quick_reactions_are_validated_and_stored_as_canonical_json(self):
		slots = ["👍", "/files/party-parrot.gif", "", "🚀"]
		self.save_quick_reactions(self.member, slots)
		self.assertEqual(get_quick_reactions(self.member.name), slots)

		# Each profile keeps its own.
		self.save_quick_reactions(self.second_member, ["🚀"])
		self.assertEqual(get_quick_reactions(self.member.name), slots)
		self.assertEqual(get_quick_reactions(self.second_member.name), ["🚀"])

		twenty = [f"emoji-{index}" for index in range(20)]
		self.save_quick_reactions(self.member, twenty)
		self.assertEqual(get_quick_reactions(self.member.name), twenty)

		self.save_quick_reactions(self.member, ["  👍  ", "", "  /files/party.gif "])
		self.assertEqual(get_quick_reactions(self.member.name), ["👍", "", "/files/party.gif"])

		for label, raw in (
			("already canonical", '["👍",""]'),
			("caller formatting", '   ["👍", ""]   '),
			("trimmed", '["  👍  ",""]'),
		):
			with self.subTest(label):
				self.save_quick_reactions(self.member, raw)
				self.assertEqual(get_profile(self.member.name).quick_reaction_emojis, '["👍",""]')

		for label, invalid in (
			("more than twenty", [f"emoji-{index}" for index in range(21)]),
			("duplicates", ["👍", "", "👍"]),
			("non-string slot", ["👍", 42]),
			("not a list", {"first": "👍"}),
		):
			with self.subTest(label), self.assertRaises(frappe.ValidationError):
				self.save_quick_reactions(self.member, invalid)

	def test_quick_reactions_and_sidebar_preferences_are_private_in_user_info(self):
		"""Sidebar preferences live on the profile, so every device the member uses shows
		the same sidebar — and only to that member."""
		self.save_as(
			self.member,
			quick_reaction_emojis='["👍"]',
			show_all_discussions=1,
			space_sidebar_sort="Alphabetical",
			hide_inactive_spaces=1,
		)
		private = (
			"quick_reaction_emojis",
			"show_all_discussions",
			"space_sidebar_sort",
			"hide_inactive_spaces",
		)

		with self.as_user(self.member):
			[own] = get_user_info(self.member.name)
		self.assertEqual(own.show_all_discussions, 1)
		self.assertEqual(own.space_sidebar_sort, "Alphabetical")
		self.assertEqual(own.hide_inactive_spaces, 1)

		with self.as_user(self.second_member):
			[other] = get_user_info(self.member.name)
		self.assertEqual(other.name, self.member.name)
		for field in private:
			self.assertNotIn(field, other)

	def test_custom_emojis_are_read_by_everyone_and_managed_by_admins(self):
		emoji = create_custom_emoji()
		for user in (self.admin, self.member, self.guest):
			with self.subTest(user=user.name), self.as_user(user):
				self.assertIn(emoji.name, frappe.get_list("GP Custom Emoji", pluck="name"))

		with self.as_user(self.member):
			with self.assertRaises(frappe.PermissionError):
				create_custom_emoji("member-emoji")
			doc = frappe.get_doc("GP Custom Emoji", emoji.name)
			doc.keywords = "changed"
			with self.assertRaises(frappe.PermissionError):
				doc.save()
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("GP Custom Emoji", emoji.name).delete()

		with self.as_user(self.admin):
			managed = create_custom_emoji("ship-it")
			managed.keywords = "ship, done"
			managed.save()
			managed.reload()
			self.assertEqual(managed.keywords, "ship, done")
			managed.delete()
		self.assertFalse(frappe.db.exists("GP Custom Emoji", managed.name))


class TestGetListQueryParams(ProfileTestCase):
	"""`get_list` serves frappe-ui's `useList`, which sends its arguments as GET query
	strings: `fields`/`filters` arrive JSON-encoded and `start`/`limit` as strings, not
	as the `dict`/`int` shapes the query builder wants."""

	def test_query_string_and_native_arguments_both_work(self):
		with self.as_user(self.member):
			from_query_string = get_list(
				fields=json.dumps(["name", "user"]),
				filters=json.dumps({"user": self.member.name}),
				start="0",
				limit="5",
			)
			# A direct Python call passes them unencoded.
			native = get_list(
				fields=["name", "user"], filters={"user": self.second_member.name}, start=0, limit=5
			)
			# The default `limit=20` means a specific row isn't guaranteed to be in this page
			# on a site with more than 20 profiles, so this only checks the call's shape.
			defaults = get_list()

		self.assertEqual([row["user"] for row in from_query_string], [self.member.name])
		self.assertEqual([row["user"] for row in native], [self.second_member.name])
		self.assertIsInstance(defaults, list)
		self.assertLessEqual(len(defaults), 20)

	def test_reads_nothing_of_another_users_account_through_a_link(self):
		frappe.db.set_value("User", self.second_member.name, "last_ip", "203.0.113.7", update_modified=False)

		with self.as_user(self.member):
			rows = get_list(
				fields=json.dumps(["name", "user.last_ip"]),
				filters=json.dumps({"user": self.second_member.name}),
			)
			self.assertIsNone(rows[0].get("last_ip"))
			# Nor one character at a time, through a filter.
			self.assertEqual(get_list(fields=["name"], filters={"user.last_ip": ["like", "203.%"]}), [])


class TestUserMerge(GameplanTestCase):
	def test_merging_two_users_keeps_the_target_profile_and_the_latest_visit(self):
		departing_user = create_member("merge-departing@example.com", "Departing")
		staying_user = create_member("merge-staying@example.com", "Staying")
		self.restore_users_after_test(departing_user, staying_user)
		reset_profile(departing_user.name)
		reset_profile(staying_user.name)
		avatar_file = frappe.get_doc(
			doctype="File",
			file_name="merge-avatar.png",
			attached_to_doctype="GP User Profile",
			attached_to_name=get_profile(departing_user.name).name,
			content=b"avatar",
		).insert(ignore_permissions=True)
		self.addCleanup(os.remove, avatar_file.get_full_path())
		departing_profile = fill_profile(
			departing_user.name,
			image=avatar_file.file_url,
			cover_image="/files/departing-cover.png",
			cover_image_position=70,
			bio="Departing bio",
		)
		staying_profile = fill_profile(
			staying_user.name,
			image=None,
			cover_image=None,
			cover_image_position=None,
			bio="Staying bio",
			readme="<p></p>",
		)

		space = create_space("Merge Space", create_community("Merge Community"))
		departing_visited_last = create_discussion("The departing user visited last", space)
		staying_visited_last = create_discussion("The staying user visited last", space)
		departing_only_discussion = create_discussion("Only the departing user visited", space)
		for discussion, user, last_visit in (
			(departing_visited_last, departing_user, "2026-12-20 10:00:00"),
			(departing_visited_last, staying_user, "2026-12-01 10:00:00"),
			(staying_visited_last, departing_user, "2026-12-02 10:00:00"),
			(staying_visited_last, staying_user, "2026-12-10 10:00:00"),
			(departing_only_discussion, departing_user, "2026-12-05 10:00:00"),
		):
			frappe.get_doc(
				doctype="GP Discussion Visit",
				user=user.name,
				discussion=discussion.name,
				last_visit=last_visit,
			).insert(ignore_permissions=True)

		target_as_typed = f" {staying_user.name.upper()} "
		frappe.rename_doc("User", departing_user.name, target_as_typed, merge=True, force=True)

		self.assertFalse(frappe.db.exists("User", departing_user.name))
		self.assertEqual(
			frappe.get_all("GP User Profile", {"user": staying_user.name}, pluck="name"),
			[staying_profile.name],
		)
		merged_profile = get_profile(staying_user.name)
		self.assertEqual(merged_profile.bio, "Staying bio")
		self.assertEqual(merged_profile.readme, departing_profile.readme)
		self.assertEqual(merged_profile.cover_image, "/files/departing-cover.png")
		self.assertEqual(merged_profile.cover_image_position, 70)
		self.assertEqual(merged_profile.image, avatar_file.file_url)
		self.assertEqual(
			frappe.db.get_value("File", avatar_file.name, "attached_to_name"), staying_profile.name
		)

		visits = frappe.get_all(
			"GP Discussion Visit",
			{"user": ["in", [departing_user.name, staying_user.name]]},
			["discussion", "user", "last_visit"],
			order_by="last_visit asc",
		)
		self.assertEqual(
			[(str(visit.discussion), visit.user, str(visit.last_visit)) for visit in visits],
			[
				(str(departing_only_discussion.name), staying_user.name, "2026-12-05 10:00:00"),
				(str(staying_visited_last.name), staying_user.name, "2026-12-10 10:00:00"),
				(str(departing_visited_last.name), staying_user.name, "2026-12-20 10:00:00"),
			],
		)

	def test_merging_a_user_into_their_own_name_in_another_case_keeps_their_data(self):
		user = create_member("merge-self@example.com", "Self")
		self.restore_users_after_test(user)
		profile = get_profile(user.name)
		discussion = create_discussion(
			"Visited", create_space("Self Merge Space", create_community("Self Merge Community"))
		)
		visit = frappe.get_doc(
			doctype="GP Discussion Visit",
			user=user.name,
			discussion=discussion.name,
			last_visit="2026-12-20 10:00:00",
		).insert(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError):
			frappe.rename_doc("User", user.name, user.name.upper(), merge=True, force=True)

		self.assertTrue(frappe.db.exists("GP User Profile", profile.name))
		self.assertTrue(frappe.db.exists("GP Discussion Visit", visit.name))
