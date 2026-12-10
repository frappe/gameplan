import frappe
from frappe.query_builder.functions import Cast, Count
from frappe.utils import create_batch

ACTIVITY_COUNT_FIELDS = ("discussions_count", "comments_count", "reactions_received", "reactions_given")


def activity_counts(users):
	Discussion = frappe.qb.DocType("GP Discussion")
	Comment = frappe.qb.DocType("GP Comment")
	Reaction = frappe.qb.DocType("GP Reaction")
	counts = {user: dict.fromkeys(ACTIVITY_COUNT_FIELDS, 0) for user in users}

	def add(field, query):
		for user, count in query.run():
			if user in counts:
				counts[user][field] += count

	live_replies = Comment.owner.isin(users) & Comment.deleted_at.isnull()
	add(
		"discussions_count",
		frappe.qb.from_(Discussion)
		.select(Discussion.owner, Count("*"))
		.where(Discussion.owner.isin(users))
		.groupby(Discussion.owner),
	)
	add(
		"comments_count",
		frappe.qb.from_(Comment).select(Comment.owner, Count("*")).where(live_replies).groupby(Comment.owner),
	)
	add(
		"reactions_given",
		frappe.qb.from_(Reaction)
		.select(Reaction.user, Count("*"))
		.where(Reaction.user.isin(users))
		.groupby(Reaction.user),
	)
	for doctype, Post, condition in (
		("GP Discussion", Discussion, Discussion.owner.isin(users)),
		("GP Comment", Comment, live_replies),
	):
		add(
			"reactions_received",
			frappe.qb.from_(Post)
			.join(Reaction)
			.on(
				(Reaction.reference_doctype == doctype) & (Reaction.reference_name == Cast(Post.name, "char"))
			)
			.select(Post.owner, Count("*"))
			.where(condition)
			.groupby(Post.owner),
		)
	return counts


def recount_activity_counts(users=None):
	"""Recount everyone's activity from the posts themselves and fix the profiles that drifted."""
	if users is None:
		users = frappe.get_all("GP User Profile", pluck="user")
	for batch in create_batch(users, 1000):
		stored = {
			row.user: row
			for row in frappe.get_all(
				"GP User Profile", filters={"user": ("in", batch)}, fields=["user", *ACTIVITY_COUNT_FIELDS]
			)
		}
		for user, values in activity_counts(batch).items():
			row = stored.get(user)
			if row and any(row[field] != value for field, value in values.items()):
				frappe.db.set_value("GP User Profile", {"user": user}, values, update_modified=False)


def bump(user, **deltas):
	deltas = {field: delta for field, delta in deltas.items() if delta}
	if not user or not deltas or frappe.flags.in_import:
		return
	Profile = frappe.qb.DocType("GP User Profile")
	query = frappe.qb.update(Profile).where(Profile.user == user)
	for field, delta in deltas.items():
		query = query.set(Profile[field], Profile[field] + delta)
	query.run()


def queue_activity_counts(users):
	users = sorted({user for user in users if user})
	if users and not frappe.flags.in_import:
		frappe.enqueue(
			"gameplan.activity_counts.recount_activity_counts",
			users=users,
			enqueue_after_commit=True,
			now=frappe.in_test,
		)


def count_new_discussion(doc, method=None):
	bump(doc.owner, discussions_count=1)


def count_reactions(post, user, change):
	bump(user, reactions_given=change)
	if post.doctype in ("GP Discussion", "GP Comment"):
		bump(post.owner, reactions_received=change)


def count_reply(doc, method=None):
	before = doc.get_doc_before_save()
	was_live = bool(before) and not before.deleted_at
	change = int(not doc.deleted_at) - int(was_live)
	if not change:
		return
	reactions = frappe.db.count(
		"GP Reaction", {"reference_doctype": doc.doctype, "reference_name": str(doc.name)}
	)
	bump(doc.owner, comments_count=change, reactions_received=change * reactions)


def refresh_owner_counts(doc, method=None):
	queue_activity_counts([doc.owner])
