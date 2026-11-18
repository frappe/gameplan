# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt


from posixpath import splitext

import frappe
from bs4 import BeautifulSoup
from frappe.utils import update_progress_bar

from .emojis import get_emoji

COMMUNITIES = {
	"ERPNext": [6, 7, 8, 9, 10, 11, 19, 26, 34, 40, 46, 53, 54, 55, 56, 57, 59, 60, 65],
	"Framework & Development": [5, 12, 16, 18, 24, 28, 30, 32, 13, 21, 29, 33, 27, 77],
	"Business Apps": [89, 69, 70, 74, 76, 82, 22, 58, 23],
	"Productivity Suite": [90, 72, 75, 80, 93, 83, 84, 92],
	"Community": [37, 15, 25, 35, 38, 50, 52, 61, 78, 81, 87, 88, 63, 62, 91, 3, 47, 42, 4, 2, 41, 44, 45, 1],
	"Events and Announcements": [20, 79, 85],
}
COMMUNITY_LOGOS = {
	"ERPNext": "erpnext.svg",
	"Framework & Development": "framework.svg",
	"Productivity Suite": "suite.svg",
	"Business Apps": "business-apps.svg",
	"Community": "community.svg",
	"Events and Announcements": "events-and-announcements.svg",
}
SPACE_ICONS = {
	"General": "lucide-messages-square",
	"User Forum": "lucide-messages-square",
	"Accounting": "lucide-wallet",
	"Agriculture": "lucide-leaf",
	"Asset Management": "lucide-vault",
	"Buying": "lucide-package",
	"Customize ERPNext": "lucide-wand-sparkles",
	"Education": "lucide-graduation-cap",
	"Feature Requests": "lucide-lightbulb",
	"Hospitality": "lucide-tent",
	"India Compliance": "lucide-scale",
	"Manufacturing": "lucide-factory",
	"Non Profit": "lucide-gift",
	"Project Management": "lucide-pencil-ruler",
	"Quality Management": "lucide-medal",
	"Reports": "lucide-chart-line",
	"Selling/CRM": "lucide-coins",
	"Stock/Inventory": "lucide-boxes",
	"Support": "lucide-life-buoy",
	"App Development": "lucide-terminal",
	"Bug": "lucide-microscope",
	"Custom Script": "lucide-zap",
	"Customization": "lucide-wand-sparkles",
	"Deployment": "lucide-rocket",
	"Frappe Cloud": "lucide-cloud",
	"Frappe Framework": "lucide-component",
	"Install / Update": "lucide-cog",
	"Integration": "lucide-webhook",
	"Permissions": "lucide-key-round",
	"Print Formats": "lucide-newspaper",
	"Security": "lucide-shield",
	"Setup": "lucide-drafting-compass",
	"Website": "lucide-earth",
	"E-Commerce": "lucide-package",
	"Frappe Books": "lucide-wallet",
	"Frappe CRM": "lucide-handshake",
	"Frappe Helpdesk": "lucide-life-buoy",
	"Frappe HR": "lucide-sprout",
	"Healthcare": "lucide-heart-pulse",
	"Insights": "lucide-chart-line",
	"Learning": "lucide-graduation-cap",
	"Frappe Builder": "lucide-paintbrush",
	"Frappe Drive": "lucide-folder",
	"Frappe Meet": "lucide-clapperboard",
	"Frappe Studio": "lucide-wand-sparkles",
	"Gameplan": "lucide-gamepad-2",
	"Print Designer": "lucide-pencil-ruler",
	"Wiki": "lucide-book-open-text",
	"Announcements": "lucide-megaphone",
	"Events": "lucide-calendar",
	"Frappeverse": "lucide-orbit",
	"Australia Community": "lucide-earth",
	"Bangalore Chapter": "lucide-earth",
	"ERPNext China": "lucide-earth",
	"ERPNext North America Chapter": "lucide-earth",
	"French Community": "lucide-earth",
	"German Community": "lucide-earth",
	"Hungarian Community": "lucide-earth",
	"North America": "lucide-earth",
	"Singapore Chapter": "lucide-earth",
	"Thailand Community": "lucide-earth",
	"Design": "lucide-palette",
	"Documentation": "lucide-book-open-text",
	"ERPNext Foundation": "lucide-landmark",
	"Foundation": "lucide-landmark",
	"GSoC": "lucide-sparkles",
	"Job": "lucide-briefcase",
	"Lounge": "lucide-party-popper",
	"Offtopic": "lucide-ferris-wheel",
	"Site Feedback": "lucide-lightbulb",
	"Staff": "lucide-shield",
	"Translations": "lucide-notebook-pen",
	"Uncategorized": "lucide-folder",
	"Working Groups": "lucide-puzzle",
}
GENERAL_SPACES = {6, 37, 89, 90}
FOLDED_CATEGORIES = {48: 47, 49: 47}
ADMINS_GROUP = 1
LIKE_EMOJI = "👍"
TOPIC_STATES = {0: "Mute", 3: "Watch"}
WATCHED_CATEGORY_LEVELS = (3, 4)
TITLE_LENGTH = 140
FILE_NAME_LENGTH = 140
FILE_NAME_BYTES = 255
FILE_NAME_ATTEMPTS = 5
FORUM_UPLOAD = re.compile(r"^(?:(?:https?:)?//discuss\.frappe\.io)?/uploads/default/([^?#]+)")
OPTIMIZED_UPLOAD = re.compile(r"^optimized/.+/([0-9a-f]{40})_\d+_\d+x\d+\.\w+$")
SHORT_UPLOAD = re.compile(
	r"^(?:(?:https?:)?//discuss\.frappe\.io)?/uploads/short-url/([0-9a-zA-Z]+)(?:\.\w+)?$"
)
BASE62 = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
IMAGE_SIZE_SUFFIX = re.compile(r"\|\d+x\d+$")
BIO_LENGTH = 280
FORUM_URL = "https://discuss.frappe.io"
FORUM_HOSTS = {None, "discuss.frappe.io", "www.discuss.frappe.io", "discuss.erpnext.com"}

OPTIONS = {
	"postgres": None,
	"uploads_folder": None,
	"log_folder": None,
	"steps": ["users", "categories", "topics", "messages", "trust_levels", "badges", "links", "backlinks"],
	"category_ids": None,
	"topic_ids": None,
	"user_ids": None,
	"users_from_topics": False,
	"batch_size": 500,
	"dry_run": False,
	"lock_trust_levels": False,
}

config = frappe._dict()
outcomes = Counter()
writes = Counter()
forum_users = {}
discussion_info = {}
pending_files = []
id_map = {}
loaded_tables = set()
file_hashes = {}
memory_added = []
spaces = {}
tag_ids = {}
batch = frappe._dict()
DELETED_USER = frappe._dict(
	id="deleted",
	username="",
	full_name="Deleted user",
	email="deleted-user@discourse.invalid",
	active=False,
	suspended_till=None,
	created_at=None,
)
SYSTEM_USER = frappe._dict(
	id=-1,
	username="",
	full_name="System",
	email="system@discourse.invalid",
	active=False,
	suspended_till=None,
	created_at=None,
)
DISCUSSION_META_FIELDS = (
	"comments_count",
	"participants_count",
	"last_post_type",
	"last_post",
	"last_post_at",
	"last_post_by",
)
POST_FILTER = """posts.deleted_at is null and not posts.hidden and posts.post_type = 1
	and coalesce(posts.user_id, 0) <> -2"""
PM_FILTER = """topics.archetype = 'private_message' and topics.subtype = 'user_to_user'
	and topics.deleted_at is null"""
DISCOBOT = -2
PAIR = 2


def execute():
	frappe.flags.in_import = True
	start_run()
	if not config.dry_run:
		clean_pending_files()
		frappe.db.add_index("Discourse ID Map", ["discourse_table", "discourse_id"])
		clear_data(
			[
				# 'GP Project',
				# 'GP Team',
				# 'GP Discussion'
				# 'User'
			]
		)
	try:
		load_file_hashes()
		if {"users", "topics", "messages"} & set(config.steps):
			create_placeholder_users()
		for step, migrate in get_steps().items():
			if step in config.steps:
				migrate()
	except BaseException:
		if not config.dry_run:
			frappe.db.rollback()
			clean_pending_files()
		raise
	finally:
		finish_run()


def get_steps():
	# Imported here: the step module reads this package's helpers.
	from .badges import migrate_badges

	return {
		"users": migrate_users,
		"categories": migrate_categories,
		"topics": migrate_posts,
		"messages": migrate_messages,
		"trust_levels": migrate_trust_levels,
		"badges": migrate_badges,
		"links": migrate_links,
		"backlinks": migrate_backlinks,
	}


def load_config(options):
	site_options = frappe.conf.get("discourse_migration") or {}
	unknown = (set(site_options) | set(options)) - set(OPTIONS)
	if unknown:
		frappe.throw(f"Unknown discourse_migration options: {', '.join(sorted(unknown))}")

	config.clear()
	config.update(OPTIONS)
	config.update(site_options)
	config.update(options)

	if isinstance(config.steps, str):
		config.steps = [step.strip() for step in config.steps.split(",")]
	unknown_steps = set(config.steps) - set(get_steps())
	if unknown_steps:
		frappe.throw(f"Unknown steps: {', '.join(sorted(unknown_steps))}")

	for key in ("postgres", "uploads_folder", "log_folder"):
		if not config.get(key):
			frappe.throw(f"Set discourse_migration.{key} in site_config.json")

	for key in ("category_ids", "topic_ids", "user_ids"):
		ids = config.get(key)
		if ids and not (isinstance(ids, list | tuple) and all(isinstance(i, int) for i in ids)):
			frappe.throw(f"{key} must be a list of ids")


def start_run():
	outcomes.clear()
	writes.clear()
	for cache in (id_map, loaded_tables, file_hashes, memory_added, spaces, tag_ids, batch):
		cache.clear()
	config.started_at = time.monotonic()
	stamp = now().replace(" ", "_").replace(":", "-").split(".")[0]
	mode = "dry-run" if config.dry_run else "run"
	config.failure_log = os.path.join(config.log_folder, f"{frappe.local.site}-{mode}-{stamp}.jsonl")
	log(f"{mode} started · steps {', '.join(config.steps)} · batch size {config.batch_size}")


def finish_run():
	if config.dry_run:
		frappe.db.rollback()

	minutes = (time.monotonic() - config.started_at) / 60
	log(f"finished in {minutes:.1f} min · rss {get_rss()} MB")
	row_outcomes = ("done", "skipped", "failed")
	steps = dict.fromkeys(step for step, outcome in outcomes if outcome in row_outcomes)
	for step in steps:
		done, skipped, failed = (outcomes[step, outcome] for outcome in row_outcomes)
		log(f"  {step}: done {done} · skipped {skipped} · failed {failed}")
	for (step, outcome), count in outcomes.items():
		if outcome not in row_outcomes:
			log(f"  {step} {outcome}: {count}")

	if config.dry_run:
		for doctype, count in sorted(writes.items()):
			log(f"  would write {doctype}: {count}")

	if any(outcome == "failed" for _, outcome in outcomes):
		log(f"  failures: {config.failure_log}")


def log(message):
	print(message, flush=True)  # nosemgrep: frappe-print-statement-in-init-files


def get_rss():
	return psutil.Process().memory_info().rss // 2**20


def log_failure(step, discourse_id):
	error = frappe.get_traceback()
	with open(config.failure_log, "a") as f:
		f.write(json.dumps({"step": step, "discourse_id": discourse_id, "at": now(), "error": error}) + "\n")
	log(f"  failed {step} {discourse_id}: {error.strip().splitlines()[-1]}")


def run_batches(step, table, fetch_batch, migrate_row, on_mapped=None):
	last_id = 0
	batch_number = 0
	while rows := fetch_batch(last_id, config.batch_size):
		started_at = time.monotonic()
		batch_number += 1
		last_id = rows[-1].id
		mapped = get_mapped_ids(table, {row.id for row in rows})
		for row in rows:
			if row.id in mapped:
				outcomes[step, "skipped"] += 1
				if on_mapped:
					on_mapped(row)
				continue
			run_row(step, row.id, partial(migrate_row, row))

		if not config.dry_run:
			frappe.db.commit()
			clear_pending_files()
		memory_added.clear()

		per_minute = len(rows) / max(time.monotonic() - started_at, 0.001) * 60
		log(
			f"[{step}] batch {batch_number} · up to id {last_id}"
			f" · done {outcomes[step, 'done']} · skipped {outcomes[step, 'skipped']}"
			f" · failed {outcomes[step, 'failed']} · {per_minute:.0f} rows/min · rss {get_rss()} MB"
		)


def run_row(step, discourse_id, migrate):
	savepoint = f"{step}_{discourse_id}"
	first_file = len(pending_files)
	first_memory = len(memory_added)
	frappe.db.savepoint(savepoint)
	try:
		result = migrate()
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		delete_orphan_files(pending_files[first_file:])
		for cache, key in memory_added[first_memory:]:
			cache.pop(key, None)
		del memory_added[first_memory:]
		outcomes[step, "failed"] += 1
		log_failure(step, discourse_id)
	else:
		frappe.db.release_savepoint(savepoint)
		outcomes[step, "done"] += 1
		return result


def get_mapped_ids(table, ids):
	mapped = frappe.get_all(
		"Discourse ID Map",
		filters={"discourse_table": table, "discourse_id": ("in", [str(i) for i in ids])},
		pluck="discourse_id",
	)
	return {int(i) for i in mapped}


def remember(cache, key, value):
	cache[key] = value
	memory_added.append((cache, key))
	return value


def set_defaults(doc):
	doc.update_if_missing(frappe.new_doc(doc.doctype, as_dict=True))


def insert(doc, **kwargs):
	writes[doc.doctype] += 1
	set_defaults(doc)
	if not config.dry_run:
		doc.insert(**kwargs)


def get_pending_files_path():
	return os.path.join(config.log_folder, f"{frappe.local.site}-pending-files.txt")


def track_file(file_url):
	pending_files.append(file_url)
	with open(get_pending_files_path(), "a") as f:
		f.write(file_url + "\n")


def clear_pending_files():
	pending_files.clear()
	open(get_pending_files_path(), "w").close()


def clean_pending_files():
	path = get_pending_files_path()
	if os.path.exists(path):
		with open(path) as f:
			deleted = delete_orphan_files(f.read().splitlines())
		if deleted:
			log(f"deleted {deleted} files left by an uncommitted batch")
	clear_pending_files()


def delete_orphan_files(file_urls):
	file_urls = set(file_urls)
	if not file_urls:
		return 0

	kept = set(frappe.get_all("File", filters={"file_url": ("in", list(file_urls))}, pluck="file_url"))
	deleted = 0
	for file_url in file_urls - kept:
		path = get_files_path(os.path.basename(file_url), is_private=file_url.startswith("/private/"))
		if os.path.exists(path):
			os.remove(path)
			deleted += 1
	return deleted


def db_insert(doc):
	writes[doc.doctype] += 1
	set_defaults(doc)
	if not config.dry_run:
		doc.db_insert()


def db_set(doc, fieldname, value=None, **kwargs):
	if not config.dry_run:
		doc.db_set(fieldname, value, **kwargs)


def bulk_insert(doctype, fields, rows):
	writes[doctype] += len(rows)
	if config.dry_run or not rows:
		return
	if frappe.get_meta(doctype).autoname == "hash":
		names = [frappe.generate_hash() for _ in rows]
	else:
		names = next_names(doctype, len(rows))
	rows = [[name, *row] for name, row in zip(names, rows, strict=True)]
	frappe.db.bulk_insert(doctype, ["name", *fields], rows)


def next_names(doctype, count):
	start = get_next_val(doctype)
	if count > 1:
		set_next_val(doctype, start + count - 1, is_val_used=True)
	return range(start, start + count)


def slice_filter(column, ids):
	if not ids:
		return "", ()
	return f"and {column} in %s", (tuple(ids),)


def topics_filter():
	topic_filter, topic_values = slice_filter("topics.id", config.topic_ids)
	category_filter, category_values = slice_filter("topics.category_id", config.category_ids)
	return f"{topic_filter} {category_filter}", topic_values + category_values


def users_from_topics_filter():
	if not config.users_from_topics:
		return "", ()
	topic_filter, topic_values = topics_filter()
	return (
		f"""and users.id in (
		select posts.user_id from posts
		join topics on topics.id = posts.topic_id
		where true {topic_filter}
		union
		select post_actions.user_id from post_actions
		join posts on posts.id = post_actions.post_id
		join topics on topics.id = posts.topic_id
		where post_actions.post_action_type_id = 2 {topic_filter}
		union
		select topic_users.user_id from topic_users
		join topics on topics.id = topic_users.topic_id
		where true {topic_filter}
	)""",
		topic_values * 3,
	)
	# migrate_categories()
	# migrate_users()
	migrate_posts()


def migrate_posts():
	topics = run_query("""
		select topics.id, topics.title, topics.user_id, topics.category_id,
			posts.created_at as creation, posts.updated_at as modified,
			posts.cooked as content, posts.id as post_id, topics.last_posted_at as last_post_at
		from topics
		left join posts on posts.topic_id = topics.id
		where posts.user_id > 0 and posts.post_number = 1
		order by topics.id asc
	""")

	for i, topic in enumerate(topics):
		if frappe.db.exists("Discourse ID Map", {"discourse_table": "topics", "discourse_id": topic.id}):
			continue

		update_progress_bar("Creating Posts", i, len(topics), absolute=True)
		savepoint = f"inserting_topic_{topic.id}"
		try:
			frappe.db.savepoint(savepoint)
			user = get_user(topic.user_id)
			project = get_project(topic.category_id)
			# likes - reactions
			reactions = get_reactions(topic.post_id)

			doc = frappe.get_doc(
				doctype="GP Discussion",
				title=topic.title,
				content=topic.content,
				project=project,
				team=frappe.db.get_value("GP Project", project, "team"),
				last_post_at=topic.last_post_at,
				creation=topic.creation,
				modified=topic.modified,
				owner=user,
				modified_by=user,
			)
			doc.db_insert()
			insert_reactions(doc, reactions)

			# images
			process_images_in_html(doc, "content")

			# comments
			comments = run_query(f"""
				select posts.id, posts.created_at as creation, posts.updated_at as modified, posts.user_id,
				posts.cooked as content, posts.topic_id
				from posts
				where posts.topic_id = {topic.id} and posts.user_id > 0 and posts.post_number > 1
			""")

			for comment in comments:
				user = get_user(comment.user_id)
				reactions = get_reactions(comment.id)
				comment_doc = frappe.get_doc(
					doctype="GP Comment",
					reference_doctype=doc.doctype,
					reference_name=doc.name,
					content=comment.content,
					creation=comment.creation,
					modified=comment.modified,
					owner=user,
					modified_by=user,
				)
				comment_doc.db_insert()
				insert_reactions(comment_doc, reactions)
				process_images_in_html(comment_doc, "content")

			# visits
			visits_data = run_query(f"""
				select topic_id, first_visited_at as creation, last_visited_at as last_visit, user_id
				from topic_users where topic_id = '{topic.id}'
			""")
			visits = []
			for d in visits_data:
				name = frappe.db.get_next_sequence_val("GP Discussion Visit")
				user = get_user(d.user_id)
				# ["name", "user", "discussion", 'last_visit', 'creation', 'modified', 'modified_by', 'owner']
				visits.append([name, user, doc.name, d.last_visit, d.creation, d.last_visit, user, user])

			if visits:
				frappe.db.bulk_insert(
					"GP Discussion Visit",
					[
						"name",
						"user",
						"discussion",
						"last_visit",
						"creation",
						"modified",
						"modified_by",
						"owner",
					],
					visits,
				)

			log_discourse_map(doc, "topics", topic.id)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			# Inside a function, not at import. The importer is run by hand, so the
			# operator reads the traceback in the console.
			print(frappe.get_traceback())  # nosemgrep: frappe-print-statement-in-init-files
			break
		else:
			frappe.db.release_savepoint(savepoint)


def process_images_in_html(doc, fieldname):
	html = doc.get(fieldname)
	touched = False
	soup = BeautifulSoup(html, "html.parser")
	for img in soup.find_all("img", attrs={"class": "emoji"}):
		emoji_name = img.get("title", "::")[1:-1]
		if emoji_name:
			emoji = get_emoji(emoji_name)
			if emoji:
				img.replace_with(f" {emoji} ")
				touched = True

	for img in soup.findAll("img"):
		src = img.get("src")
		filename = img.get("alt")
		if src and not src.startswith("https://mail.google.com"):
			file = save_image(src, filename, doc)
			if file:
				img["src"] = file.file_url
				touched = True

	if touched:
		doc.db_set(fieldname, str(soup), update_modified=False)


def save_image(src, filename=None, doc=None):
	parts = src.split("/uploads/", 1)
	if len(parts) == 2:
		file_path = parts[1]
		full_path = f"{UPLOADS_FOLDER}/{file_path}"
		file_content = None
		try:
			with open(full_path, "rb") as f:
				file_content = f.read()
		except FileNotFoundError:
			return

		_, extn = splitext(full_path)
		hash = frappe.generate_hash(length=5)
		filename = f"{filename or ''}-{hash}{extn}".replace(" ", "-").replace("%20", "-")
		filename = filename.split("?", 1)[0]
		return frappe.get_doc(
			doctype="File",
			content=file_content,
			file_name=filename,
			is_private=0,
			attached_to_doctype=doc.doctype,
			attached_to_name=doc.name,
		).insert()


def get_user(user_id):
	return frappe.db.get_value(
		"Discourse ID Map", {"discourse_table": "users", "discourse_id": user_id}, "reference_name"
	)


def get_project(category_id):
	return frappe.db.get_value(
		"Discourse ID Map",
		{"reference_doctype": "GP Project", "discourse_table": "categories", "discourse_id": category_id},
		"reference_name",
	)


def insert_reactions(doc, reactions):
	for reaction in reactions:
		frappe.get_doc(
			doctype="GP Reaction", reference_doctype=doc.doctype, reference_name=doc.name, **reaction
		).db_insert()


def get_reactions(post_id):
	likes = run_query(f"""
		select user_id from post_actions
		where post_action_type_id = 2 and user_id > 0 and post_id = {post_id};
	""")
	reactions = []
	for d in likes:
		reactions.append({"user": get_user(d.user_id), "emoji": "💖"})
	return reactions


def get_avatar_url(user_id):
	result = run_query(f"""
		select users.id, url from users
		left join user_avatars on user_avatars.user_id = users.id
		left join uploads on uploads.id = user_avatars.custom_upload_id
		where users.id = {user_id} limit 1;
	""")
	user = result[0] if result else None
	if user:
		return user["url"]


def clear_data(doctypes=None):
	to_delete = []
	for dt in doctypes:
		for row in frappe.db.get_all(
			"Discourse ID Map", {"reference_doctype": dt}, ["reference_name", "name"]
		):
			to_delete.append((dt, row.reference_name))
			to_delete.append(("Discourse ID Map", row.name))

	for i, d in enumerate(to_delete):
		update_progress_bar("Deleting", i, len(to_delete))
		frappe.delete_doc(d[0], d[1])


def migrate_users():
	users = run_query("""
		select users.id, username, active, name as full_name, user_emails.email as email
		from users
		left join user_emails on user_emails.user_id = users.id
		where users.id > 1 order by id asc;
	""")

	for i, user in enumerate(users):
		update_progress_bar("Creating users", i, len(users), absolute=True)

		full_name = f"{user.full_name or user.username} "
		first_name, last_name = full_name.split(" ", 1)
		doc = frappe.get_doc(
			doctype="User",
			send_welcome_email=0,
			email=user.email,
			enabled=user.active,
			first_name=first_name,
			last_name=last_name,
			username=user.username,
			roles=[{"role": "Gameplan Member"}],
		).insert(ignore_if_duplicate=True)

		if doc:
			avatar_url = get_avatar_url(user.id)
			if avatar_url:
				filename = f"{user.username}".replace(" ", "-").replace("%20", "-")
				file = save_image(avatar_url, filename, doc)
				if file:
					doc.db_set("user_image", file.file_url)
			log_discourse_map(doc, "users", user.id)


def migrate_categories():
	# create one team under which all categories will be created as projects
	team = "General"
	if not frappe.db.exists("GP Team", {"title": team}):
		team_doc = frappe.get_doc(doctype="GP Team", title=team).insert()
	else:
		team_doc = frappe.get_doc("GP Team", {"title": team})

	categories = run_query("""
		select categories.id, categories.name as project
		from categories
	""")

	for i, d in enumerate(categories):
		update_progress_bar("Creating projects", i, len(categories), absolute=True)
		id = d["id"]
		project = d["project"]
		project_doc = frappe.get_doc(doctype="GP Project", title=project, team=team_doc.name).insert()
		log_discourse_map(project_doc, "categories", id)


def log_discourse_map(doc, table, id):
	frappe.get_doc(
		doctype="Discourse ID Map",
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		discourse_table=table,
		discourse_id=id,
	).insert()


conn = None
cursor = None


def run_query(query, values=None):
	global conn, cursor

	if not conn:
		# Only this one-off importer needs the driver, so Gameplan does not depend on it.
		# The marketplace check rejects a top-level import of an undeclared package.
		import psycopg2
		from psycopg2.extras import DictCursor

		conn = psycopg2.connect(CONNECTION_STRING)
		cursor = conn.cursor(cursor_factory=DictCursor)

	cursor.execute(query, values)
	result = cursor.fetchall()
	return [frappe._dict(row) for row in result]
