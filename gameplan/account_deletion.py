import frappe
from frappe import _
from frappe.model.naming import append_number_if_name_exists
from frappe.model.rename_doc import rename_doc

REQUEST = "Personal Data Deletion Request"
OPEN_STATUSES = ("Pending Verification", "Pending Approval")


@frappe.whitelist(methods=["POST"])
def request_account_deletion():
	"""Email the signed-in member a link to confirm deleting their account.

	Once they confirm, a site admin approves, then the account is deleted and anonymised.
	"""
	user = frappe.session.user
	if user in ("Guest", "Administrator"):
		frappe.throw(_("This account can't be deleted"), frappe.PermissionError)
	existing = frappe.db.get_value(
		REQUEST, {"email": user, "status": ("in", OPEN_STATUSES)}, ["name", "status"], as_dict=True
	)
	if existing and existing.status == "Pending Approval":
		frappe.throw(_("You already confirmed. A site admin will review your request soon."))
	if existing:
		frappe.get_doc(REQUEST, existing.name).send_verification_mail()
		return
	frappe.get_doc(doctype=REQUEST, email=user).insert(ignore_permissions=True)


def clear_deleted_account(doc, method, old_name, new_name, merge=False):
	if not frappe.flags.in_personal_data_deletion:
		return
	label = _("Deleted user")
	frappe.db.set_value("User", new_name, {"first_name": label, "last_name": "", "full_name": label})
	profile = frappe.db.get_value("GP User Profile", {"user": new_name})
	if profile:
		clear_profile(profile, label)


def clear_profile(name, label):
	profile = frappe.get_doc("GP User Profile", name)
	profile.update(
		{
			"full_name": label,
			"bio": "",
			"readme": "",
			"image": "",
			"original_image": "",
			"cover_image": "",
			"bento_cards": [],
		}
	)
	profile.flags.ignore_profile_ownership = True
	profile.save(ignore_permissions=True)
	new_name = append_number_if_name_exists("GP User Profile", "deleted-user")
	rename_doc("GP User Profile", name, new_name, force=True, show_alert=False, ignore_permissions=True)
