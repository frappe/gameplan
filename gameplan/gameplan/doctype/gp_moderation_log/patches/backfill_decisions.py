import frappe
from frappe.utils import add_to_date, get_datetime

from gameplan.approval_access import submission_project
from gameplan.approvals import log_decision
from gameplan.permissions import get_content_project

ACTIONS = {"Approved": "Approve", "Rejected": "Reject", "Withdrawn": "Withdraw"}


def execute():
	backfill_submissions()
	backfill_reviews()


def backfill_submissions():
	logged = set(
		frappe.get_all("GP Moderation Log", filters={"submission": ["is", "set"]}, pluck="submission")
	)
	for submission in frappe.get_all(
		"GP Submission",
		filters={"status": ["in", list(ACTIONS)]},
		fields=["name", "owner", "status", "decision_note", "decided_by", "decided_at", "modified"],
		order_by="creation asc",
	):
		if submission.name in logged:
			continue
		doc = frappe.get_doc("GP Submission", submission.name)
		log_decision(
			submission.name,
			ACTIONS[submission.status],
			submission.decision_note,
			submission_project(doc),
			submission.decided_by or submission.owner,
			submission.decided_at or submission.modified,
		)


def backfill_reviews():
	logged = set(frappe.get_all("GP Moderation Log", filters={"review": ["is", "set"]}, pluck="review"))
	for review in frappe.get_all(
		"GP Review",
		filters={"status": "Resolved", "decision": ["is", "set"]},
		fields=[
			"name",
			"reference_doctype",
			"reference_name",
			"decision",
			"decision_note",
			"decided_by",
			"decided_at",
			"modified",
		],
		order_by="creation asc",
	):
		if review.name in logged:
			continue
		target = {
			"comment" if review.reference_doctype == "GP Comment" else "discussion": review.reference_name
		}
		decided_at = get_datetime(review.decided_at or review.modified)
		matches = frappe.get_all(
			"GP Moderation Log",
			filters={
				**target,
				"review": ["is", "not set"],
				"submission": ["is", "not set"],
				"creation": [
					"between",
					[add_to_date(decided_at, seconds=-10), add_to_date(decided_at, seconds=10)],
				],
			},
			pluck="name",
			order_by="creation desc",
			limit=1,
		)
		if matches:
			frappe.db.set_value("GP Moderation Log", matches[0], "review", review.name, update_modified=False)
			continue
		if not frappe.db.exists(review.reference_doctype, review.reference_name):
			continue
		project = get_content_project(frappe.get_doc(review.reference_doctype, review.reference_name))
		log = frappe.get_doc(
			doctype="GP Moderation Log",
			**target,
			action=review.decision,
			review=review.name,
			community=frappe.db.get_value("GP Project", project, "team") or "",
			reason=review.decision_note or "",
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"GP Moderation Log",
			log.name,
			{"owner": review.decided_by or "Administrator", "creation": decided_at},
			update_modified=False,
		)
