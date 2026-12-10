import frappe
from frappe.query_builder import Criterion

from gameplan.approvals import community_submissions
from gameplan.community_bans import can_moderate_community, moderation_scope
from gameplan.paging import page_start
from gameplan.permissions import moderatable_project_names
from gameplan.reporting import project_teams

BAN_HISTORY_USER_PAGE_SIZE = 20


@frappe.whitelist(methods=["GET", "POST"])
def ban_users(community: str, query: str = "", after: str = ""):
	if not can_moderate_community(community):
		frappe.throw("Only community moderators can perform this action", frappe.PermissionError)
	query = (query or "").strip()
	if len(query) > 100:
		frappe.throw("Search text must be at most 100 characters")
	if query and len(query) < 2:
		return {"items": [], "has_more": False, "next_cursor": ""}

	User = frappe.qb.DocType("User")
	Log = frappe.qb.DocType("GP Moderation Log")
	community_bans = (
		frappe.qb.from_(Log)
		.select(Log.user)
		.where(
			(Log.community == community)
			& Log.action.isin(["Ban", "Unban", "Ban Changed", "Restriction Expired"])
		)
	)
	users = (
		frappe.qb.from_(User)
		.select(User.name, User.full_name, User.user_image)
		.where(User.name.isin(community_bans))
	)
	if query:
		escaped_query = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
		prefix = f"{escaped_query}%"
		users = users.where(
			(User.full_name.like(prefix)) | (User.email.like(prefix)) | (User.name.like(prefix))
		)
	if after:
		users = users.where(User.name > after)

	rows = users.orderby(User.name).limit(BAN_HISTORY_USER_PAGE_SIZE + 1).run(as_dict=True)
	has_more = len(rows) > BAN_HISTORY_USER_PAGE_SIZE
	items = rows[:BAN_HISTORY_USER_PAGE_SIZE]
	return {
		"items": items,
		"has_more": has_more,
		"next_cursor": items[-1].name if has_more else "",
	}


POST_ACTIONS = ["Hide", "Restore", "Delete Spam", "Auto Hide"]
USER_ACTIONS = ["Ban", "Unban", "Ban Changed", "Restriction Expired", "Author Cleanup", "Undo Cleanup"]
APPROVAL_ACTIONS = ["Approve", "Reject", "Withdraw"]


def history_sources(community):
	projects = moderatable_project_names(community)
	Discussion = frappe.qb.DocType("GP Discussion")
	Comment = frappe.qb.DocType("GP Comment")
	Log = frappe.qb.DocType("GP Moderation Log")
	discussions = frappe.qb.from_(Discussion).select(Discussion.name).where(Discussion.project.isin(projects))
	replies = (
		frappe.qb.from_(Comment)
		.select(Comment.name)
		.where((Comment.reference_doctype == "GP Discussion") & Comment.reference_name.isin(discussions))
	)
	post_actions = Log.action.isin(POST_ACTIONS)
	Submission = frappe.qb.DocType("GP Submission")
	submissions = community_submissions(projects).select(Submission.name)
	return {
		"discussion": (
			Log.discussion.isin(discussions)
			& (post_actions | Log.action.isin(["Slow Mode Changed", "Slow Mode Expired"])),
			Log.discussion,
		),
		"reply": (Log.comment.isin(replies) & post_actions, Log.comment),
		"user": ((Log.community == community) & Log.action.isin(USER_ACTIONS), Log.user),
		"approval": (Log.submission.isin(submissions) & Log.action.isin(APPROVAL_ACTIONS), Log.submission),
		"report": (
			Log.review.notnull()
			& (Log.review != "")
			& (Log.discussion.isin(discussions) | Log.comment.isin(replies)),
			Log.review,
		),
	}


@frappe.whitelist(methods=["GET", "POST"])
def history(
	community: str = "", kind: str = "all", target: str = "", start: int = 0, all_communities: int = 0
):
	communities = moderation_scope(
		community, all_communities, "Only Community moderators can perform this action"
	)
	if not isinstance(kind, str) or kind not in {"all", "discussion", "reply", "user", "approval", "report"}:
		frappe.throw("Unsupported history target")
	if not isinstance(target, str) or (target and kind == "all"):
		frappe.throw("Choose a target type before filtering history")
	Log = frappe.qb.DocType("GP Moderation Log")
	scopes = [history_sources(name) for name in communities]
	if kind == "all":
		criterion = Criterion.any(source[0] for sources in scopes for source in sources.values())
	else:
		criterion = Criterion.any(sources[kind][0] for sources in scopes)
		if target:
			criterion &= scopes[0][kind][1] == target
	# Resolve current targets before pagination. Orphan logs retain their restricted storage.
	rows = (
		frappe.qb.from_(Log)
		.select(
			Log.name,
			Log.action,
			Log.owner,
			Log.creation,
			Log.reason,
			Log.discussion,
			Log.comment,
			Log.user,
			Log.previous_slow_mode_seconds,
			Log.slow_mode_seconds,
			Log.previous_expires_at,
			Log.expires_at,
			Log.title,
			Log.cleanup,
			Log.submission,
			Log.review,
			Log.community,
		)
		.where(criterion)
		.orderby(Log.creation, order=frappe.qb.desc)
		.orderby(Log.name, order=frappe.qb.desc)
		.offset(page_start(start))
		.limit(41)
	).run(as_dict=True)
	from gameplan.restrictions import iso_expiry

	cleanups = [row.cleanup for row in rows if row.action == "Author Cleanup"]
	undone = set(
		frappe.get_all(
			"GP Moderation Log",
			filters={"action": "Undo Cleanup", "cleanup": ["in", cleanups]},
			pluck="cleanup",
		)
		if cleanups
		else []
	)
	for row in rows:
		row.expires_at = iso_expiry(row.expires_at)
		row.previous_expires_at = iso_expiry(row.previous_expires_at)
		row.undone = row.cleanup in undone
		# Removal logs keep the restricted original title; only cleanup summaries are public here.
		if row.action not in ("Author Cleanup", "Undo Cleanup"):
			row.pop("title")
	add_decision_details(rows)
	posts = post_discussions(rows)
	add_post_titles(rows, posts)
	if frappe.utils.cint(all_communities):
		add_post_communities(rows, posts)
	return {"items": rows[:40], "has_more": len(rows) > 40}


def add_decision_details(rows):
	submission_names = [row.submission for row in rows if row.submission]
	review_names = [row.review for row in rows if row.review]
	submissions = (
		{
			s.name: s
			for s in frappe.get_all(
				"GP Submission",
				filters={"name": ["in", submission_names]},
				fields=["name", "owner", "title", "discussion", "edit_name"],
			)
		}
		if submission_names
		else {}
	)
	decisions = (
		dict(
			frappe.get_all(
				"GP Review", filters={"name": ["in", review_names]}, fields=["name", "decision"], as_list=True
			)
		)
		if review_names
		else {}
	)
	for row in rows:
		submission = submissions.get(row.submission)
		if submission:
			row.author = submission.owner
			row.submission_kind = (
				"Edit" if submission.edit_name else "Reply" if submission.discussion else "Discussion"
			)
			row.submission_title = submission.title
		if row.review:
			row.review_decision = decisions.get(row.review)


def post_discussions(rows):
	comments = [row.comment for row in rows if row.comment]
	comment_discussions = {
		str(name): str(discussion)
		for name, discussion in (
			frappe.get_all("GP Comment", {"name": ["in", comments]}, ["name", "reference_name"], as_list=True)
			if comments
			else []
		)
	}
	return {
		row.name: str(row.discussion) if row.discussion else comment_discussions.get(str(row.comment))
		for row in rows
		if row.discussion or row.comment
	}


def add_post_titles(rows, posts):
	discussions = list({post for post in posts.values() if post})
	titles = {
		str(name): title
		for name, title in (
			frappe.get_all("GP Discussion", {"name": ["in", discussions]}, ["name", "title"], as_list=True)
			if discussions
			else []
		)
	}
	for row in rows:
		if row.name in posts:
			row.post_title = titles.get(posts[row.name])


def add_post_communities(rows, posts):
	discussions = list({post for post in posts.values() if post})
	projects = {
		str(name): project
		for name, project in (
			frappe.get_all("GP Discussion", {"name": ["in", discussions]}, ["name", "project"], as_list=True)
			if discussions
			else []
		)
	}
	teams = project_teams(set(projects.values()))
	for row in rows:
		post = posts.get(row.name)
		if post:
			row.community = teams.get(str(projects.get(post))) or row.community
