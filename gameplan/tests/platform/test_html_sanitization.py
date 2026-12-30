# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

"""What happens to user-written HTML on its way into the database, and when edit
history is read back.

Editor nodes are stored as plain HTML, and most of them fail silently if sanitization
drops a part:

- A collapsible section is `<details open=""><summary>title</summary><div
  data-type="collapsible-content">…</div></details>`. A dropped `<summary>` loses the
  title, a dropped `open` reopens every collapsed section on reload, and a dropped
  `data-type` leaves the body outside the node so the section can no longer close.
- A footnote is a marker in the text, `<sup data-type="footnote-reference"
  data-id="…">1</sup>`, and a note in one list after the last block, `<ol
  data-type="footnotes"><li data-type="footnote" data-id="…">…</li></ol>`. The editor
  pairs them through `data-id`, so a dropped `data-id` or `data-type` detaches the
  note and the editor makes a new, empty one on the next edit.

`details` and `summary` come from frappe's `acceptable_elements`, so these tests also pin
a dependency: if a future frappe drops them, this fails instead of mangling saved posts.
"""

import frappe
from frappe.tests import UnitTestCase

from gameplan.tests.base import GameplanTestCase
from gameplan.tests.fixtures import create_comment, create_community, create_discussion, create_space
from gameplan.utils.sanitizer import sanitize_content
from gameplan.utils.utils import get_document_revisions, html_to_text, remove_empty_trailing_paragraphs

OPEN_SECTION = (
	'<details open=""><summary>Deploy steps</summary>'
	'<div data-type="collapsible-content"><p>ssh in</p></div></details>'
)

# The absence of `open` is the closed state, so an added attribute is as wrong as a
# dropped one.
CLOSED_SECTION = (
	"<details><summary>Deploy steps</summary>"
	'<div data-type="collapsible-content"><p>ssh in</p></div></details>'
)

FOOTNOTES = (
	'<p>Ship on Friday<sup data-id="a1" data-type="footnote-reference">1</sup> '
	'after review<sup data-id="b2" data-type="footnote-reference">2</sup></p>'
	'<ol data-type="footnotes">'
	'<li data-id="a1" data-type="footnote"><p>Unless it is a <strong>holiday</strong>.</p></li>'
	'<li data-id="b2" data-type="footnote"><p>Two approvals.</p></li>'
	"</ol>"
)


class TestSanitizeContent(UnitTestCase):
	def test_editor_content_survives_unchanged(self):
		for name, html in {
			# Written the way nh3 serializes it, so a second save changes nothing.
			"links, styles and tables": (
				'<p data-id="1">Hi <a href="https://frappe.io/" rel="noopener noreferrer">link</a> '
				'<span style="color:red">red</span></p>'
				'<table><tbody><tr><td colwidth="120">a</td><th colwidth="80">b</th></tr></tbody></table>'
			),
			"an open section": OPEN_SECTION,
			"a closed section": CLOSED_SECTION,
			"marks in a section title": (
				'<details open=""><summary>Deploy <strong>now</strong></summary>'
				'<div data-type="collapsible-content"><p>ssh in</p></div></details>'
			),
			"a nested section": (
				'<details open=""><summary>Outer</summary>'
				f'<div data-type="collapsible-content">{OPEN_SECTION}</div></details>'
			),
			"footnotes": FOOTNOTES,
			"an uploaded image": '<img src="/private/files/photo.png" width="300">',
		}.items():
			with self.subTest(name):
				self.assertEqual(sanitize_content(html), html)

	def test_scripts_handlers_and_unsafe_urls_are_removed(self):
		self.assertEqual(
			sanitize_content('<p onclick="alert(1)">hi<script>alert(2)</script></p>'), "<p>hi</p>"
		)
		# Allowing the editor's tags must not open a hole inside them.
		for html, removed in (
			("<details open><summary>t<script>alert(1)</script></summary></details>", "<script>"),
			('<details open onclick="alert(1)"><summary>t</summary></details>', "onclick"),
			(
				'<ol data-type="footnotes"><li data-id="a1" data-type="footnote">'
				"<p>t<script>alert(1)</script></p></li></ol>",
				"<script>",
			),
			(
				'<p>x<sup data-id="a1" data-type="footnote-reference" onclick="alert(1)">1</sup></p>',
				"onclick",
			),
			('<a href="javascript:alert(1)">x</a>', "javascript:"),
			('<img src="data:image/png;base64,AA">', "data:"),
			('<p style="color: red; behavior: url(x.htc)">x</p>', "behavior"),
			('<iframe src="https://evil.example/page"></iframe>', "evil.example"),
			# An allowed domain must be the whole host or its parent, not any part of the URL.
			('<iframe src="https://youtube.com.x.example/"></iframe>', "x.example"),
			('<iframe src="https://youtube.com@x.example/"></iframe>', "x.example"),
			('<iframe src="https://notyoutube.com/"></iframe>', "notyoutube.com"),
			('<iframe src="https://youtube.community/"></iframe>', "youtube.community"),
			('<iframe src="//www.youtube.com/embed/abc"></iframe>', "youtube.com"),
			('<iframe src="//youtube.com.x.example/"></iframe>', "x.example"),
			('<iframe src="https://x.example\\@www.youtube.com/embed/abc"></iframe>', "x.example"),
			('<iframe src="https://x.example&#92;foo.youtube.com/embed/abc"></iframe>', "x.example"),
		):
			with self.subTest(removed=removed, html=html):
				self.assertNotIn(removed, sanitize_content(html))
		self.assertIn("color", sanitize_content('<p style="color: red; behavior: url(x.htc)">x</p>'))

		youtube = sanitize_content(
			'<iframe src="https://www.youtube.com/embed/abc" onload="alert(1)" allowfullscreen></iframe>'
		)
		self.assertIn('src="https://www.youtube.com/embed/abc"', youtube)
		self.assertIn("allowfullscreen", youtube)
		self.assertNotIn("onload", youtube)
		for src in ("https://player.vimeo.com/video/1", "https://embed.figma.com/design/abc"):
			with self.subTest(src=src):
				self.assertIn(f'src="{src}"', sanitize_content(f'<iframe src="{src}"></iframe>'))

		# What the editor sends for an upload that has not finished, or failed.
		self.assertEqual(sanitize_content('<p>x<img width="600" loading="true"></p>'), "<p>x</p>")
		self.assertEqual(sanitize_content('<p><img src="blob:http://localhost/abc"></p>'), "<p></p>")
		self.assertEqual(sanitize_content('<img data-src="/private/files/x.png">'), "")

	def test_html_to_text_strips_tags_and_unescapes(self):
		self.assertEqual(html_to_text("<p>Tom &amp; <b>Jerry</b></p>"), "Tom & Jerry")


class TestRemoveEmptyTrailingParagraphs(UnitTestCase):
	"""Only genuinely trailing empty `<br>` and `<p>` go.

	Regression for line breaks typed in the editor being dropped on save, which glued
	"demo.<br>TLDR" into "demo.TLDR". Walking element tags only (`find_all(True)`) is blind
	to text nodes, so a `<br>` followed by plain text looked trailing.
	"""

	def test_trailing_empty_blocks_are_removed(self):
		for html in ("<p>hello</p><p></p>", "<p>hello</p><br>", "<p>hello</p><p></p><br><p></p>"):
			with self.subTest(html=html):
				self.assertEqual(remove_empty_trailing_paragraphs(html), "<p>hello</p>")

	def test_breaks_and_blocks_followed_by_content_are_kept(self):
		self.assertEqual(
			remove_empty_trailing_paragraphs("<p>hello</p><p>world</p>"), "<p>hello</p><p>world</p>"
		)
		for html, breaks in (
			# The shape from the bug report: the breaks after the last element (the link)
			# survive because real text follows them.
			(
				"<p>and the <a href='#'>dtln-rs demo</a>.<br>TLDR: less choppy.<br>"
				"Let's give this a spin.</p>",
				2,
			),
			# A break between two lines of one paragraph is layout, not a stray empty block.
			("<p>line one<br>line two</p>", 1),
		):
			with self.subTest(html=html):
				out = remove_empty_trailing_paragraphs(html)
				self.assertEqual(out.count("<br"), breaks, f"hard breaks were stripped: {out}")
				self.assertNotIn("demo</a>.TLDR", out)


class TestStoredContentRoundTrip(GameplanTestCase):
	def test_saved_posts_keep_sections_and_footnotes(self):
		space = create_space("Sanitization Space", create_community("Sanitization Community"))

		def stored(doc):
			return frappe.db.get_value(doc.doctype, doc.name, "content")

		for content in (OPEN_SECTION, CLOSED_SECTION, FOOTNOTES):
			with self.subTest(content=content):
				discussion = create_discussion("With editor nodes", space, content=content)
				self.assertEqual(stored(discussion), content)
				self.assertEqual(stored(create_comment(discussion, content=content)), content)

		# validate() and before_save() both sanitize, so an edit is a second pass over
		# already-sanitized content: it must be a fixed point.
		discussion = create_discussion("Edited", space, content=OPEN_SECTION)
		discussion.content = CLOSED_SECTION
		discussion.save(ignore_permissions=True)
		self.assertEqual(stored(discussion), CLOSED_SECTION)

	def test_edit_history_is_sanitized_again(self):
		# A Version can hold content saved under older, looser rules.
		space = create_space("Sanitization Space", create_community("Sanitization Community"))
		discussion = create_discussion("History", space, content="<p>now</p>")
		frappe.get_doc(
			doctype="Version",
			ref_doctype=discussion.doctype,
			docname=str(discussion.name),
			data=frappe.as_json(
				{
					"changed": [
						[
							"content",
							'<p>old</p><iframe src="https://youtube.com.x.example/"></iframe>',
							"<p>now</p><script>alert(1)</script>",
						]
					]
				},
				indent=None,
			),
		).insert(ignore_permissions=True)

		[revision] = get_document_revisions(discussion.doctype, discussion.name)
		self.assertEqual(revision["old_value"], "<p>old</p><iframe></iframe>")
		self.assertEqual(revision["new_value"], "<p>now</p>")
