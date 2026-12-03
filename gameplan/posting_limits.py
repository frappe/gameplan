"""Transactional, per-account forum quotas with UTC elapsed-time windows."""

import math
from datetime import datetime, timedelta, timezone

import frappe
from frappe.utils import cint, get_datetime

import gameplan
from gameplan.api import require_admin
from gameplan.approval_files import publishing_submission

FIELDS = ("discussions_hour", "discussions_day", "replies_hour", "replies_day")
# Daily limits on reactions, edits and reports (D137), enforced in action_limits.
DAILY = ("reactions_day", "edits_day", "reports_day")
# Cap field: (count_post_contents key, singular, plural).
CAPS = {
	"max_links": ("links", "link", "links"),
	"max_images": ("images", "image", "images"),
	"max_attachments": ("attachments", "file or video", "files or videos"),
	"max_mentions": ("mentions", "mention", "mentions"),
}
MAX_LIMIT = 10000


@frappe.whitelist(methods=["GET", "POST"])
def settings():
	"""Return site posting settings to global admins."""
	require_admin()
	return policy()


@frappe.whitelist(methods=["POST"])
def save_settings(
	enabled: int,
	discussions_hour: int,
	discussions_day: int,
	replies_hour: int,
	replies_day: int,
	caps_enabled: int = 0,
	max_links: int = 20,
	max_images: int = 20,
	max_attachments: int = 10,
	max_mentions: int = 10,
	daily_enabled: int = 0,
	reactions_day: int = 50,
	edits_day: int = 30,
	reports_day: int = 20,
):
	"""Save the global-admin posting policy and content caps, with zero disabling an individual limit."""
	require_admin()
	doc = frappe.get_doc("GP Posting Settings")
	doc.update(
		dict(
			enabled=enabled,
			discussions_hour=discussions_hour,
			discussions_day=discussions_day,
			replies_hour=replies_hour,
			replies_day=replies_day,
			caps_enabled=caps_enabled,
			max_links=max_links,
			max_images=max_images,
			max_attachments=max_attachments,
			max_mentions=max_mentions,
			daily_enabled=daily_enabled,
			reactions_day=reactions_day,
			edits_day=edits_day,
			reports_day=reports_day,
		)
	)
	doc.save()
	return policy()


@frappe.whitelist(methods=["GET", "POST"])
def status(kind: str):
	"""Return only the current account's posting wait and the applicable limit."""
	if kind not in ("discussion", "reply"):
		frappe.throw("Choose discussion or reply")
	if frappe.session.user == "Guest":
		frappe.throw("Sign in to post", frappe.PermissionError)
	return allowance(kind)


def record(doc, method=None):
	kind = kind_for(doc)
	publication = publishing_submission.get()
	if not kind or (publication and publication[0] is doc):
		return
	user = frappe.session.user
	# Share the account-first lock order with approvals and slow mode.
	frappe.db.get_value("User", user, "name", for_update=True)
	wait = allowance(kind, for_update=True)
	if wait["retry_after"]:
		if kind == "reply":
			from gameplan.slow_mode import status as slow_status

			slow = slow_status(str(doc.reference_name))
			if slow["retry_after"] > wait["retry_after"]:
				frappe.throw(
					f"Slow mode: wait {slow['retry_after']} seconds before replying again.",
					frappe.RateLimitExceededError,
				)
		frappe.throw(
			f"Posting limit: {wait['limit']}. Try again in {wait['retry_after']} seconds.",
			frappe.RateLimitExceededError,
		)
	frappe.get_doc(doctype="GP Posting Event", user=user, kind=kind, accepted_at=utc_now()).insert(
		ignore_permissions=True
	)


def policy():
	doc = frappe.get_cached_doc("GP Posting Settings")
	return {
		"enabled": cint(doc.enabled),
		"caps_enabled": cint(doc.caps_enabled),
		"daily_enabled": cint(doc.daily_enabled),
		**{key: cint(doc.get(key)) for key in (*FIELDS, *CAPS, *DAILY)},
	}


def check_caps(doc):
	"""Refuse a forum post body over a site content cap. Callers apply the staff exemption."""
	from gameplan.new_user_limits import count_post_contents
	from gameplan.trust_levels import LEVEL_3, level_of

	config = policy()
	if not config["caps_enabled"]:
		return
	level = level_of()
	if level is not None and level >= LEVEL_3:
		# Level 3 members and Level 4 members skip the content caps (D116).
		return
	counts = count_post_contents(doc.content)
	for field, (key, singular, plural) in CAPS.items():
		cap = config[field]
		if cap and counts[key] > cap:
			noun = singular if cap == 1 else plural
			frappe.throw(f"Posts can have up to {cap} {noun}.", title="Per-post limit")


def allowance(kind, *, for_update=False):
	result = {"retry_after": 0, "limit": ""}
	config = policy()
	if not config["enabled"] or gameplan.is_admin():
		return result
	from gameplan.trust_levels import LEVEL_2, level_of

	prefix = "discussions" if kind == "discussion" else "replies"
	level = level_of()
	# Members and above may post twice as often (D116).
	factor = 2 if level is not None and level >= LEVEL_2 else 1
	limits = [
		(config[f"{prefix}_hour"] * factor, 3600, "hour"),
		(config[f"{prefix}_day"] * factor, 86400, "24 hours"),
	]
	maximum = max(count for count, _, _ in limits)
	if not maximum:
		return result
	now = utc_now()
	Event = frappe.qb.DocType("GP Posting Event")
	query = (
		frappe.qb.from_(Event)
		.select(Event.accepted_at)
		.where(
			(Event.user == frappe.session.user)
			& (Event.kind == kind)
			& (Event.accepted_at > now - timedelta(days=1))
		)
		.orderby(Event.accepted_at, order=frappe.qb.desc)
		.limit(maximum)
	)
	# A locking read sees submissions committed after MariaDB's earlier request snapshot.
	if for_update:
		query = query.for_update()
	times = query.run(pluck=True)
	for count, seconds, label in limits:
		if not count or len(times) < count:
			continue
		retry = max(
			0, math.ceil((get_datetime(times[count - 1]) + timedelta(seconds=seconds) - now).total_seconds())
		)
		if retry > result["retry_after"]:
			noun = kind if count == 1 else prefix
			result = {"retry_after": retry, "limit": f"{count} {noun} per {label}"}
	return result


def kind_for(doc):
	if doc.doctype == "GP Discussion":
		return "discussion"
	if doc.doctype == "GP Comment" and doc.reference_doctype == "GP Discussion":
		return "reply"


def prune():
	"""Delete one indexed batch of expired quota events per scheduler run."""
	Event = frappe.qb.DocType("GP Posting Event")
	names = (
		frappe.qb.from_(Event)
		.select(Event.name)
		.where(Event.accepted_at <= utc_now() - timedelta(days=1))
		.orderby(Event.accepted_at)
		.limit(10000)
		.run(pluck=True)
	)
	if names:
		frappe.db.delete("GP Posting Event", {"name": ["in", names]})


def utc_now():
	# Internal quota timestamps are UTC, independent of site/user time zones and DST.
	return datetime.now(timezone.utc).replace(tzinfo=None)


def clear_user(doc, method=None):
	frappe.db.delete("GP Posting Event", {"user": doc.name})
