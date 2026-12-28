"""Generate public discussion previews after checking anonymous access."""

import hashlib
import io
import json
import subprocess
from functools import lru_cache

import frappe
from PIL import Image, ImageDraw, ImageFont
from werkzeug.wrappers import Response

from gameplan.public_access import public_access_enabled
from gameplan.public_payload import handles_for
from gameplan.public_seo import author_names, public_viewer, read_public_doc, text_preview


# nosemgrep: guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)
def image(discussion: str, v: str = ""):
	"""The share card image for a public discussion."""
	if not public_access_enabled():
		frappe.throw("Page not found", frappe.DoesNotExistError)
	with public_viewer():
		post = read_public_doc("GP Discussion", discussion)
		space = read_public_doc("GP Project", post.project)
		community = read_public_doc("GP Team", space.team)
		handle = handles_for([post.owner]).get(post.owner)
		data = {
			"title": text_preview(post.title),
			"description": text_preview(post.content),
			"place": " · ".join(filter(None, (community.title, space.title))) or "Discussion",
			"author": author_names([handle]).get(handle, "") if handle else "",
			"replies": post.comments_count or 0,
		}
	digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
	key = f"gameplan:share-card:v3:{digest}"
	if (content := frappe.cache.get_value(key)) is None:
		content = render_card(**data)
		frappe.cache.set_value(key, content, expires_in_sec=3600)
	return Response(content, mimetype="image/png", headers={"Cache-Control": "private, no-store"})


@lru_cache(maxsize=16)
def load_font(path, size):
	return ImageFont.truetype(path, size)


def font(weight, size):
	path = frappe.get_app_path("frappe", "public", "css", "fonts", "inter", f"Inter-{weight}.woff2")
	return load_font(path, size)


@lru_cache(maxsize=4096)
def supports(face, character):
	if character.isspace():
		return True
	missing, glyph = face.getmask(chr(0x10FFFF)), face.getmask(character)
	return glyph.size != missing.size or bytes(glyph) != bytes(missing)


@lru_cache(maxsize=128)
def fallback_font(codepoints, size):
	try:
		cmd = ["fc-match", "-f", "%{file}", ":charset=" + " ".join(f"{c:x}" for c in codepoints)]
		match = subprocess.run(cmd, capture_output=True, text=True, timeout=2, check=True)
		return load_font(match.stdout.strip(), size)
	except (OSError, ValueError, subprocess.SubprocessError):
		return None


def text_font(text, weight, size):
	face = font(weight, size)
	if missing := tuple(sorted({ord(c) for c in text if not supports(face, c)})):
		if (fb := fallback_font(missing, size)) and all(supports(fb, c) for c in text):
			face = fb
	return "".join(c if supports(face, c) else "?" for c in text), face


def lines(draw, text, face, width, limit):
	words, result, line = " ".join((text or "").split())[:500].split(" "), [], ""
	for word in words:
		while word and draw.textlength(word, font=face) > width and len(result) < limit:
			if line:
				result.append(line)
				line = ""
			cut = 1
			while cut < len(word) and draw.textlength(word[: cut + 1], font=face) <= width:
				cut += 1
			result.append(word[:cut])
			word = word[cut:]
		if len(result) >= limit:
			break
		cand = f"{line} {word}".strip()
		if line and draw.textlength(cand, font=face) > width:
			result.append(line)
			line = word
		else:
			line = cand
	if line and len(result) < limit:
		result.append(line)
	if len(result) >= limit and " ".join(result) != " ".join(words):
		last = result[-1]
		while last and draw.textlength(last + "…", font=face) > width:
			last = last[:-1]
		result[-1] = last.rstrip() + "…"
	return result


def render_card(title, description, place, author, replies):
	img = Image.new("RGB", (1200, 630), "#faf9f6")
	draw = ImageDraw.Draw(img)
	logo_path = frappe.get_app_path("gameplan", "public", "gameplan_logo_256.png")
	logo = Image.open(logo_path).convert("RGBA").resize((52, 52), Image.Resampling.LANCZOS)
	img.paste(logo, (72, 57), logo)
	draw.text((140, 61), "Gameplan", font=font("SemiBold", 35), fill="#242424")

	def draw_block(text, weight, size, x, y, width, max_lines, fill, step=0):
		clean, face = text_font(text, weight, size)
		for line in lines(draw, clean, face, width, max_lines):
			draw.text((x, y), line, font=face, fill=fill)
			y += step
		return y

	draw_block(place, "SemiBold", 22, 72, 163, 1056, 1, "#616161")
	y = draw_block(title, "SemiBold", 62, 72, 215, 1040, 3, "#171717", 76)
	draw_block(description, "Regular", 27, 74, y + 18, 1030, 1 if y >= 430 else 2, "#646464", 37)
	draw.line((72, 516, 1128, 516), fill="#e6e3dd", width=2)
	footer = "  ·  ".join(
		[*([author] if author else []), f"{replies} {'reply' if replies == 1 else 'replies'}"]
	)
	draw_block(footer, "Medium", 25, 72, 548, 1056, 1, "#616161")
	output = io.BytesIO()
	img.save(output, format="PNG", optimize=True)
	return output.getvalue()
