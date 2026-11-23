app_name = "gameplan"
app_title = "Gameplan"
app_publisher = "Frappe Technologies Pvt Ltd"
app_description = "Team discussion and collaboration tool"
app_email = "faris@frappe.io"
app_license = "AGPLv3"
app_icon_url = "/assets/gameplan/manifest/favicon-180.png"
app_icon_title = "Gameplan"
app_icon_route = "/g"
require_type_annotated_api_methods = True

add_to_apps_screen = [
	{
		"name": "gameplan",
		"logo": "/assets/gameplan/manifest/favicon-196.png",
		"title": "Gameplan",
		"route": "/g",
		"has_permission": "gameplan.api.can_access_gameplan",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/gameplan/css/gameplan.css"
# app_include_js = "/assets/gameplan/js/gameplan.js"

# include js, css files in header of web template
# web_include_css = "/assets/gameplan/css/gameplan.css"
# web_include_js = "/assets/gameplan/js/gameplan.js"

email_css = ["/assets/gameplan/css/email_digest.css"]

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "gameplan/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Fixtures

# The Gameplan roles are *not* fixtures. Fixture sync deletes and re-inserts every row on
# each migrate, which fires Role.on_update and re-evaluates every user holding the role.
# gameplan.roles.sync_roles creates the roles instead, and only when they are missing.

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# "Role": "home_page"
# }

website_route_rules = [
	{"from_route": "/g/<path:app_path>", "to_route": "g"},
]

website_redirects = [
	{"source": r"/teams(/.*)?", "target": r"/g\1"},
]

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "gameplan.utils.jinja_methods",
# 	"filters": "gameplan.utils.jinja_filters"
# }

# Full Text Search
# ------------------

sqlite_search = ["gameplan.search_sqlite.GameplanSearch"]

# Installation
# ------------

before_install = "gameplan.install.before_install"
after_install = "gameplan.install.after_install"

# Creates any Gameplan role that went missing. A no-op on a healthy site — it never writes
# to a Role that already exists, so migrate cannot trip Role.on_update. See gameplan/roles.py.
# sync_agent_instructions keeps the MCP agent guide current. See gameplan/mcp.py.
after_migrate = [
	"gameplan.roles.sync_roles",
	"gameplan.mcp.sync_agent_instructions",
	"gameplan.badges.catalog.sync",
]

# Uninstallation
# ------------

# before_uninstall = "gameplan.uninstall.before_uninstall"
# after_uninstall = "gameplan.uninstall.after_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "gameplan.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

permission_query_conditions = {
	"File": "gameplan.approval_access.file_query_conditions",
	"GP Submission": "gameplan.approval_access.query_conditions",
	"GP Team": "gameplan.permissions.team_query_conditions",
	"GP Project": "gameplan.permissions.project_query_conditions",
	"GP Discussion": "gameplan.gameplan.doctype.gp_discussion.gp_discussion.get_permission_query_conditions",
	"GP Task": "gameplan.gameplan.doctype.gp_task.gp_task.get_permission_query_conditions",
	"GP Comment": "gameplan.gameplan.doctype.gp_comment.gp_comment.get_permission_query_conditions",
	"GP Poll": "gameplan.gameplan.doctype.gp_poll.gp_poll.get_permission_query_conditions",
	"GP Page": "gameplan.gameplan.doctype.gp_page.gp_page.get_permission_query_conditions",
	"GP Activity": "gameplan.permissions.activity_query_conditions",
	"GP Draft": "gameplan.permissions.draft_query_conditions",
	"GP Bookmark": "gameplan.permissions.bookmark_query_conditions",
	# Per-user state — see gameplan/per_user_state.py for why if_owner cannot express this.
	"GP Notification": "gameplan.per_user_state.notification_query_conditions",
	"GP Project Visit": "gameplan.per_user_state.project_visit_query_conditions",
	"GP Discussion Visit": "gameplan.per_user_state.discussion_visit_query_conditions",
	"GP Pinned Project": "gameplan.per_user_state.pinned_project_query_conditions",
	"GP Followed Project": "gameplan.per_user_state.followed_project_query_conditions",
	"GP Guest Access": "gameplan.permissions.guest_access_query_conditions",
}

has_permission = {
	"GP Submission": "gameplan.approval_access.has_permission",
	"File": "gameplan.moderated_file.file_has_permission",
	"GP Team": "gameplan.permissions.team_has_permission",
	"GP Project": "gameplan.permissions.project_has_permission",
	"GP Discussion": "gameplan.gameplan.doctype.gp_discussion.gp_discussion.has_permission",
	"GP Task": "gameplan.gameplan.doctype.gp_task.gp_task.has_permission",
	"GP Comment": "gameplan.gameplan.doctype.gp_comment.gp_comment.has_permission",
	"GP Poll": "gameplan.gameplan.doctype.gp_poll.gp_poll.has_permission",
	"GP Page": "gameplan.gameplan.doctype.gp_page.gp_page.has_permission",
	"GP User Profile": "gameplan.gameplan.doctype.gp_user_profile.gp_user_profile.has_permission",
	"GP Activity": "gameplan.permissions.activity_has_permission",
	"GP Bookmark": "gameplan.permissions.bookmark_has_permission",
	"GP Notification": "gameplan.per_user_state.notification_has_permission",
	"GP Project Visit": "gameplan.per_user_state.project_visit_has_permission",
	"GP Discussion Visit": "gameplan.per_user_state.discussion_visit_has_permission",
	"GP Pinned Project": "gameplan.per_user_state.pinned_project_has_permission",
	"GP Followed Project": "gameplan.per_user_state.followed_project_has_permission",
	"GP Guest Access": "gameplan.permissions.guest_access_has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {"File": "gameplan.moderated_file.ModeratedFile"}

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Personal Data Deletion Request": {
		"on_update": "gameplan.account_deletion.anonymise_on_confirmation",
	},
	"GP Team": {
		"on_trash": [
			"gameplan.approval_policy.delete_counters",
			"gameplan.watched_words.delete_rules",
			"gameplan.restrictions.clear_state",
		]
	},
	"*": {
		"on_trash": "gameplan.mixins.on_delete.on_trash",
		"validate": "gameplan.community_bans.validate_participation",
	},
	# Discourse-style limits on Gameplan Guests posting in a space only because it is public.
	"GP Discussion": {
		"on_update": [
			"gameplan.watched_word_actions.flag",
			"gameplan.auto_hide.recheck_moved",
			"gameplan.badges.on_post_change",
		],
		"on_trash": [
			"gameplan.reporting.protect_pending_reviews",
			"gameplan.slow_mode.clear_state",
			"gameplan.badges.on_post_trash",
		],
		"before_insert": ["gameplan.approval_policy.guard_publication", "gameplan.posting_limits.record"],
		"validate": [
			"gameplan.new_user_limits.check_new_user_limits",
			"gameplan.action_limits.check_edit",
			"gameplan.slow_mode.protect_settings",
			"gameplan.watched_word_actions.validate",
			"gameplan.site_settings.check_post",
		],
		"after_insert": [
			"gameplan.new_user_limits.record_first_day_post",
			"gameplan.approval_policy.record_accepted",
			"gameplan.trust_levels.check_after_post",
		],
		"after_delete": "gameplan.activity_counts.refresh_owner_counts",
	},
	"GP Comment": {
		"on_update": [
			"gameplan.watched_word_actions.flag",
			"gameplan.activity_counts.refresh_reply_counts",
			"gameplan.badges.on_post_change",
		],
		"on_trash": [
			"gameplan.reporting.protect_pending_reviews",
			"gameplan.slow_mode.preserve_deleted_reply",
			"gameplan.badges.on_post_trash",
		],
		"before_insert": [
			"gameplan.approval_policy.guard_publication",
			"gameplan.posting_limits.record",
			"gameplan.slow_mode.record_reply",
		],
		"validate": [
			"gameplan.new_user_limits.check_new_user_limits",
			"gameplan.action_limits.check_edit",
			"gameplan.reporting.protect_pending_reviews",
			"gameplan.watched_word_actions.validate",
			"gameplan.site_settings.check_post",
		],
		"after_insert": [
			"gameplan.new_user_limits.record_first_day_post",
			"gameplan.approval_policy.record_accepted",
			"gameplan.trust_levels.check_after_post",
		],
		"on_update": "gameplan.activity_counts.refresh_reply_counts",
		"after_delete": "gameplan.activity_counts.refresh_owner_counts",
	},
	"GP Reaction": {
		"before_insert": "gameplan.action_limits.check_reaction",
		"after_insert": "gameplan.badges.on_reaction_change",
		"on_trash": "gameplan.badges.on_reaction_change",
	},
	"GP User Profile": {"on_update": "gameplan.badges.on_profile_change"},
	"GP Discussion Visit": {"on_update": "gameplan.badges.on_discussion_visit"},
	"GP Poll": {
		"validate": [
			"gameplan.new_user_limits.check_new_user_limits",
			"gameplan.action_limits.check_edit",
			"gameplan.site_settings.check_poll",
		],
		"after_insert": "gameplan.new_user_limits.record_first_day_post",
	},
	"User": {
		"before_insert": "gameplan.site_settings.check_email_domain",
		"after_insert": "gameplan.gameplan.doctype.gp_user_profile.gp_user_profile.create_user_profile",
		"on_trash": [
			"gameplan.gameplan.doctype.gp_user_profile.gp_user_profile.delete_user_profile",
			"gameplan.gameplan.doctype.gp_guest_access.gp_guest_access.on_user_delete",
			"gameplan.approval_policy.delete_counters",
			"gameplan.slow_mode.clear_state",
			"gameplan.posting_limits.clear_user",
			"gameplan.restrictions.clear_state",
			"gameplan.trust_levels.delete_user_rows",
			"gameplan.badges.on_user_trash",
		],
		"on_update": [
			"gameplan.gameplan.doctype.gp_user_profile.gp_user_profile.on_user_update",
			"gameplan.site_settings.join_default_communities",
		],
	},
}

on_login = ["gameplan.restrictions.require_not_suspended", "gameplan.www.g.on_login"]
auth_hooks = ["gameplan.restrictions.require_not_suspended"]

# Public access: frappe's generic REST routes and doctype-wide realtime rooms would hand
# anonymous visitors data that gameplan.public_payload never cleans, and the public read
# paths need a per-IP rate limit. See public_access.py.
before_request = [
	"gameplan.public_access.refuse_generic_routes_for_anonymous",
	"gameplan.public_access.limit_anonymous_request_rate",
	"gameplan.watched_word_payload.guard_source_routes",
	"gameplan.trust_levels.record_visit",
]
after_request = [
	"gameplan.watched_word_payload.after_request",
	"gameplan.guest_payload.hide_guest_identity_data",
]
override_whitelisted_methods = {
	"frappe.realtime.has_permission": "gameplan.public_access.realtime_has_permission",
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"all": [
		"gameplan.gameplan.doctype.gp_draft.gp_draft.publish_due_drafts",
		"gameplan.restrictions.expire_due",
		"gameplan.slow_mode.expire_due",
		"gameplan.posting_limits.prune",
		"gameplan.badges.engine.process_queue",
	],
	"hourly": ["gameplan.gameplan.doctype.gp_invitation.gp_invitation.expire_invitations"],
	"daily": [
		"gameplan.demo.demo.generate_data_daily",
		"gameplan.email_digest.send_due_email_digests",
		"gameplan.trust_levels.nightly",
		"gameplan.badges.engine.nightly",
	],
	# Every five minutes, not hourly: the mail is still hourly inside a user's active hours,
	# but the closing mail has to go out as the hours end (notifications/delivery.py).
	"cron": {"*/5 * * * *": ["gameplan.notifications.delivery.send_batches"]},
}

# scheduler_events = {
# 	"all": [
# 		"gameplan.tasks.all"
# 	],
# 	"daily": [
# 		"gameplan.tasks.daily"
# 	],
# 	"hourly": [
# 		"gameplan.tasks.hourly"
# 	],
# 	"weekly": [
# 		"gameplan.tasks.weekly"
# 	],
# 	"monthly": [
# 		"gameplan.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "gameplan.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.client.get_list": "gameplan.extends.client.get_list"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "gameplan.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]


# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"gameplan.auth.validate"
# ]

# Translation
# --------------------------------

# Make link fields search translated document names for these DocTypes
# Recommended only for DocTypes which have limited documents with untranslated names
# For example: Role, Gender, etc.
# translated_search_doctypes = []
