"""Idempotent setup run after every migrate."""

import frappe

from frappe_ai_assistant.frappe_ai_assistant import MANAGER_ROLE, SETTINGS, USER_ROLE

DEFAULT_PROMPTS = [
	("What can you help me with?", "English", None),
	("Why is this order still pending?", "English", "Sales Order"),
	("Which items are still pending from this supplier?", "English", "Purchase Order"),
	("Show me the stock of an item", "English", None),
	("Aaj kitne Sales Orders bane hain?", "Hinglish", None),
	("Is invoice ka payment kyun pending hai?", "Hinglish", "Sales Invoice"),
]


DEFAULT_IMPORT_DOCTYPES = [
	# (DocType, allow_insert, allow_update) — administrators can change this list in Chikku AI Settings
	("Customer", 1, 1), ("Supplier", 1, 1), ("Item", 1, 0), ("Item Price", 1, 1), ("Contact", 1, 0), ("Address", 1, 0),
	("Lead", 1, 0), ("Sales Order", 1, 0), ("Purchase Order", 1, 0), ("Quotation", 1, 0), ("Material Request", 1, 0),
]


def after_migrate():
	ensure_roles()
	ensure_settings()
	ensure_new_setting_defaults()
	ensure_import_doctypes()
	ensure_credit_defaults()
	from frappe_ai_assistant.frappe_ai_assistant.knowledge.index import ensure_fulltext_index

	ensure_fulltext_index()


def ensure_credit_defaults():
	if frappe.db.exists("DocType", "Chikku AI Credit Wallet") and not frappe.db.exists("Chikku AI Credit Wallet", "BUSINESS"):
		from frappe_ai_assistant.frappe_ai_assistant.services.credits import apply_credit_entry, get_or_create_wallet

		get_or_create_wallet(wallet_key="BUSINESS")
		apply_credit_entry(
			wallet_key="BUSINESS",
			entry_type="Admin Grant",
			credits_delta=100.0,
			notes="Initial onboarding business AI credits",
			idempotency_key="onboarding::BUSINESS::initial",
			user="Administrator",
		)
	if frappe.db.exists("DocType", "Chikku AI Credit Package") and not frappe.db.count("Chikku AI Credit Package"):
		for idx, (name, credits, amount, badge, desc) in enumerate(
			[
				("Starter Pack (500 Credits)", 500, 499, "Starter", "Ideal for daily ERP queries and insights."),
				("Growth Pack (2,500 Credits)", 2500, 1999, "Popular", "Best value for teams using AI Chat, Imports & Analytics."),
				("Enterprise Pack (10,000 Credits)", 10000, 6999, "Best Value", "High-volume business AI assistant usage."),
			],
			start=1,
		):
			doc = frappe.get_doc({
				"doctype": "Chikku AI Credit Package",
				"package_name": name,
				"credits": credits,
				"amount": amount,
				"currency": "INR",
				"badge": badge,
				"description": desc,
				"enabled": 1,
				"sort_order": idx * 10,
			})
			doc.insert(ignore_permissions=True)


def ensure_roles():
	for role in (USER_ROLE, MANAGER_ROLE):
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def ensure_settings():
	saved = frappe.db.sql("select count(*) from `tabSingles` where doctype=%s", SETTINGS)[0][0]
	if saved:
		return
	doc = frappe.get_doc(SETTINGS)
	for df in frappe.get_meta(SETTINGS).fields:
		if df.default is not None and doc.get(df.fieldname) in (None, ""):
			doc.set(df.fieldname, df.default)
	for prompt, lang, dt in DEFAULT_PROMPTS:
		doc.append("suggested_prompts", {"prompt": prompt, "language": lang, "reference_doctype": dt})
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = True
	doc.save()


def ensure_new_setting_defaults():
	"""Fields added in later releases get their default once (existing values are never overwritten)."""
	stored = set(frappe.db.sql_list("select field from `tabSingles` where doctype=%s", SETTINGS))
	changed = False
	for df in frappe.get_meta(SETTINGS).fields:
		if df.default is not None and df.fieldname not in stored and df.fieldtype not in ("Table", "Table MultiSelect"):
			frappe.db.set_single_value(SETTINGS, df.fieldname, df.default)
			changed = True
	if changed:
		frappe.clear_document_cache(SETTINGS, SETTINGS)


def ensure_import_doctypes():
	if frappe.db.count("Chikku AI Import DocType", {"parent": SETTINGS}):
		return
	doc = frappe.get_doc(SETTINGS)
	for dt, ins, upd in DEFAULT_IMPORT_DOCTYPES:
		if frappe.db.exists("DocType", dt):
			doc.append("import_doctypes", {"reference_doctype": dt, "allow_insert": ins, "allow_update": upd})
	doc.flags.ignore_permissions = True
	doc.save()
