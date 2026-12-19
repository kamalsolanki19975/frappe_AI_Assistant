"""Frontend Administration, Role Permissions, AI Providers, Business Credits & Razorpay APIs."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt
from frappe.utils.password import get_decrypted_password

from frappe_ai_assistant.frappe_ai_assistant import MANAGER_ROLE, PROVIDER, SETTINGS, USER_ROLE
from frappe_ai_assistant.frappe_ai_assistant.audit.logger import audit
from frappe_ai_assistant.frappe_ai_assistant.security.access import (
	is_admin,
	require_access,
	require_admin,
)
from frappe_ai_assistant.frappe_ai_assistant.services import credits as credit_service
from frappe_ai_assistant.frappe_ai_assistant.services import razorpay_service

SETTINGS_FIELDS_SCALAR = [
	"enabled", "assistant_name", "description", "greeting_enabled", "personality", "response_style",
	"system_instructions", "default_language", "auto_detect_language", "hindi_enabled", "hinglish_enabled",
	"reasoning_provider", "reasoning_model", "fallback_provider", "fallback_model",
	"fast_provider", "fast_model", "vision_provider", "vision_model",
	"context_message_limit", "max_context_chars", "max_response_tokens", "temperature",
	"timeout_seconds", "max_retries", "max_tool_calls_per_turn", "streaming_enabled",
	"chat_enabled", "erp_context_enabled", "erp_read_tools_enabled", "draft_actions_enabled",
	"voice_enabled", "image_processing_enabled", "attachments_enabled", "excel_enabled",
	"import_enabled", "analytics_enabled", "document_intelligence_enabled", "knowledge_enabled",
	"workflow_intelligence_enabled", "notifications_enabled",
	"user_requests_per_minute", "user_requests_per_day", "user_daily_token_limit",
	"monthly_cost_limit", "max_upload_mb", "allowed_access_roles",
	"credits_enabled", "credit_scope", "credits_per_1k_tokens", "min_credits_per_turn", "low_credit_threshold",
	"razorpay_enabled", "razorpay_mode", "razorpay_currency", "razorpay_key_id",
]


def _parse(val, default=None):
	if val is None:
		return default if default is not None else {}
	if isinstance(val, str):
		val = val.strip()
		if not val:
			return default if default is not None else {}
		try:
			return json.loads(val)
		except ValueError:
			frappe.throw(_("Invalid JSON payload."))
	return val


@frappe.whitelist(methods=["GET", "POST"])
def get_billing_overview() -> dict:
	"""Available to any permitted Chikku AI user: returns wallet balance, packs, and safe Razorpay config."""
	settings = require_access()
	wallet = credit_service.get_wallet_balance(settings, frappe.session.user)
	packages = frappe.get_all(
		"Chikku AI Credit Package",
		filters={"enabled": 1},
		fields=["name", "package_name", "credits", "amount", "currency", "badge", "description", "sort_order"],
		order_by="sort_order asc, amount asc",
		limit_page_length=25,
	)
	ledger = frappe.get_all(
		"Chikku AI Credit Ledger",
		filters={"wallet": wallet["wallet_key"]},
		fields=["name", "creation", "entry_type", "credits_delta", "balance_after", "amount_paid",
				"currency", "user", "provider", "model", "tokens_used", "payment_order_id", "notes"],
		order_by="creation desc",
		limit_page_length=30,
	)
	txns = frappe.get_all(
		"Chikku AI Payment Transaction",
		filters={"wallet": wallet["wallet_key"]},
		fields=["name", "creation", "package", "credits_to_grant", "amount", "currency", "status",
				"razorpay_order_id", "razorpay_payment_id", "paid_by", "paid_on"],
		order_by="creation desc",
		limit_page_length=20,
	)
	key_id = cstr(settings.get("razorpay_key_id")).strip()
	has_secret = bool(get_decrypted_password(SETTINGS, SETTINGS, "razorpay_key_secret", raise_exception=False))
	return {
		"wallet": wallet,
		"packages": packages,
		"ledger": ledger,
		"transactions": txns,
		"is_admin": is_admin(),
		"razorpay": {
			"enabled": bool(cint(settings.get("razorpay_enabled"))),
			"mode": cstr(settings.get("razorpay_mode") or "Test"),
			"currency": cstr(settings.get("razorpay_currency") or "INR"),
			"key_id": key_id,
			"ready": bool(cint(settings.get("razorpay_enabled")) and key_id and has_secret),
		},
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_admin_console() -> dict:
	"""Full frontend admin data: providers, all settings, roles & users, credits, Razorpay config."""
	require_admin()
	settings = frappe.get_doc(SETTINGS)
	provider_rows = frappe.get_all(
		PROVIDER,
		fields=["name", "provider_name", "provider_type", "enabled", "base_url", "default_model",
				"timeout_seconds", "max_retries", "supports_tools", "supports_streaming", "supports_vision",
				"top_p", "reasoning_budget", "default_max_tokens", "last_test_status", "last_tested_on"],
		order_by="modified desc",
	)
	for p in provider_rows:
		p["has_api_key"] = bool(get_decrypted_password(PROVIDER, p["name"], "api_key", raise_exception=False))

	settings_dict = {f: settings.get(f) for f in SETTINGS_FIELDS_SCALAR}
	settings_dict["has_razorpay_key_secret"] = bool(
		get_decrypted_password(SETTINGS, SETTINGS, "razorpay_key_secret", raise_exception=False)
	)
	settings_dict["has_razorpay_webhook_secret"] = bool(
		get_decrypted_password(SETTINGS, SETTINGS, "razorpay_webhook_secret", raise_exception=False)
	)
	settings_dict["capability_roles"] = [
		{"capability": r.capability, "role": r.role}
		for r in (settings.get("capability_roles") or [])
	]

	extra_roles = [r.strip() for r in cstr(settings.get("allowed_access_roles")).split(",") if r.strip()]
	ai_roles = sorted({USER_ROLE, MANAGER_ROLE, *extra_roles})
	all_roles = frappe.get_all("Role", filters={"disabled": 0}, pluck="name", order_by="name asc", limit_page_length=200)
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		fields=["name", "full_name", "email"],
		order_by="full_name asc",
		limit_page_length=100,
	)
	if users:
		user_names = [u["name"] for u in users]
		role_rows = frappe.get_all(
			"Has Role",
			filters={"parent": ["in", user_names], "parenttype": "User"},
			fields=["parent", "role"],
			limit_page_length=1000,
		)
		by_user = {}
		for rr in role_rows:
			by_user.setdefault(rr["parent"], []).append(rr["role"])
		for u in users:
			u["roles"] = by_user.get(u["name"], [])

	billing = get_billing_overview()
	billing["packages_all"] = frappe.get_all(
		"Chikku AI Credit Package",
		fields=["name", "package_name", "credits", "amount", "currency", "badge", "description", "enabled", "sort_order"],
		order_by="sort_order asc, amount asc",
		limit_page_length=50,
	)
	return {
		"providers": provider_rows,
		"settings": settings_dict,
		"ai_roles": ai_roles,
		"all_roles": all_roles,
		"users": users,
		"billing": billing,
		"webhook_url": frappe.utils.get_url(
			"/api/method/frappe_ai_assistant.frappe_ai_assistant.api.billing.razorpay_webhook"
		),
	}


@frappe.whitelist(methods=["POST"])
def save_provider(payload) -> dict:
	require_admin()
	data = _parse(payload, {})
	name = cstr(data.get("provider_name") or data.get("name")).strip()
	if not name:
		frappe.throw(_("Provider Name is required."))

	if frappe.db.exists(PROVIDER, name):
		doc = frappe.get_doc(PROVIDER, name)
	else:
		doc = frappe.get_doc({"doctype": PROVIDER, "provider_name": name})

	for f in ("provider_type", "base_url", "default_model"):
		if f in data:
			doc.set(f, cstr(data[f]).strip())
	for f in ("enabled", "supports_tools", "supports_streaming", "supports_vision"):
		if f in data:
			doc.set(f, cint(data[f]))
	for f in ("timeout_seconds", "max_retries", "reasoning_budget", "default_max_tokens"):
		if f in data and data[f] not in (None, ""):
			doc.set(f, cint(data[f]))
	if "top_p" in data and data["top_p"] not in (None, ""):
		doc.set("top_p", flt(data["top_p"]))
	if cstr(data.get("api_key")).strip():
		doc.api_key = cstr(data["api_key"]).strip()

	doc.flags.ignore_permissions = True
	doc.save()
	if cint(data.get("set_as_main")):
		frappe.db.set_single_value(SETTINGS, "reasoning_provider", doc.name)
		frappe.db.set_single_value(SETTINGS, "reasoning_model", doc.default_model)
		if doc.supports_vision:
			frappe.db.set_single_value(SETTINGS, "vision_provider", doc.name)
			frappe.db.set_single_value(SETTINGS, "vision_model", doc.default_model)
		frappe.clear_document_cache(SETTINGS, SETTINGS)
	return {"ok": True, "name": doc.name, "default_model": doc.default_model}


@frappe.whitelist(methods=["POST"])
def delete_provider(provider: str) -> dict:
	require_admin()
	name = cstr(provider).strip()
	if not name or not frappe.db.exists(PROVIDER, name):
		frappe.throw(_("Provider not found."))
	settings = frappe.get_doc(SETTINGS)
	for slot in ("reasoning", "fallback", "fast", "vision", "embedding", "stt", "tts"):
		if settings.get(f"{slot}_provider") == name:
			settings.set(f"{slot}_provider", None)
			settings.set(f"{slot}_model", None)
	settings.flags.ignore_permissions = True
	settings.save()
	frappe.delete_doc(PROVIDER, name, ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def save_settings(payload) -> dict:
	require_admin()
	data = _parse(payload, {})
	doc = frappe.get_doc(SETTINGS)
	for f in SETTINGS_FIELDS_SCALAR:
		if f in data:
			doc.set(f, data[f])
	if cstr(data.get("razorpay_key_secret")).strip():
		doc.razorpay_key_secret = cstr(data["razorpay_key_secret"]).strip()
	if cstr(data.get("razorpay_webhook_secret")).strip():
		doc.razorpay_webhook_secret = cstr(data["razorpay_webhook_secret"]).strip()
	if "capability_roles" in data and isinstance(data["capability_roles"], list):
		doc.set("capability_roles", [])
		for r in data["capability_roles"]:
			if r.get("capability") and r.get("role"):
				doc.append("capability_roles", {"capability": r["capability"], "role": r["role"]})
	doc.flags.ignore_permissions = True
	doc.save()
	audit("settings_updated", "Info", details={"keys": sorted(data.keys())}, durable=False)
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def create_role(role_name: str, grant_ai_access: int = 1) -> dict:
	require_admin()
	name = cstr(role_name).strip()
	if not name:
		frappe.throw(_("Role name is required."))
	if not frappe.db.exists("Role", name):
		frappe.get_doc({"doctype": "Role", "role_name": name, "desk_access": 1}).insert(ignore_permissions=True)
	if cint(grant_ai_access):
		s = frappe.get_doc(SETTINGS)
		existing = [r.strip() for r in cstr(s.get("allowed_access_roles")).split(",") if r.strip()]
		if name not in existing and name not in (USER_ROLE, MANAGER_ROLE, "System Manager"):
			existing.append(name)
			s.allowed_access_roles = ", ".join(existing)
			s.flags.ignore_permissions = True
			s.save()
	audit("role_created", "Info", details={"role": name, "grant_ai_access": bool(cint(grant_ai_access))}, durable=False)
	return {"ok": True, "role": name}


@frappe.whitelist(methods=["POST"])
def update_user_roles(user: str, roles) -> dict:
	require_admin()
	target = cstr(user).strip()
	if not target or not frappe.db.exists("User", target):
		frappe.throw(_("User not found."))
	desired = set(_parse(roles, []))
	settings = frappe.get_doc(SETTINGS)
	extra = {r.strip() for r in cstr(settings.get("allowed_access_roles")).split(",") if r.strip()}
	managed_ai_roles = {USER_ROLE, MANAGER_ROLE, *extra}

	user_doc = frappe.get_doc("User", target)
	kept = [r.role for r in user_doc.roles if r.role not in managed_ai_roles]
	for r in sorted(desired & managed_ai_roles):
		if frappe.db.exists("Role", r):
			kept.append(r)
	user_doc.set("roles", [{"role": r} for r in kept])
	user_doc.flags.ignore_permissions = True
	user_doc.save()
	audit("user_ai_roles_updated", "Info", reference_doctype="User", reference_name=target,
		  details={"ai_roles": sorted(desired & managed_ai_roles)}, durable=False)
	return {"ok": True, "user": target, "roles": kept}


@frappe.whitelist(methods=["POST"])
def adjust_credits(wallet_key: str = "BUSINESS", credits_delta: float = 0.0, notes: str = "") -> dict:
	require_admin()
	delta = flt(credits_delta, 2)
	if delta == 0:
		frappe.throw(_("Credit adjustment cannot be zero."))
	entry_type = "Admin Grant" if delta > 0 else "Admin Deduction"
	res = credit_service.apply_credit_entry(
		wallet_key=cstr(wallet_key).strip() or "BUSINESS",
		entry_type=entry_type,
		credits_delta=delta,
		user=frappe.session.user,
		notes=cstr(notes)[:300] or f"Manual {entry_type} by {frappe.session.user}",
	)
	return {"ok": True, **res}


@frappe.whitelist(methods=["POST"])
def save_credit_package(payload) -> dict:
	require_admin()
	data = _parse(payload, {})
	name = cstr(data.get("package_name") or data.get("name")).strip()
	if not name:
		frappe.throw(_("Package Name is required."))
	if frappe.db.exists("Chikku AI Credit Package", name):
		doc = frappe.get_doc("Chikku AI Credit Package", name)
	else:
		doc = frappe.get_doc({"doctype": "Chikku AI Credit Package", "package_name": name})
	doc.credits = flt(data.get("credits"), 2)
	doc.amount = flt(data.get("amount"), 2)
	doc.currency = cstr(data.get("currency") or "INR").upper()
	doc.badge = cstr(data.get("badge"))
	doc.description = cstr(data.get("description"))
	doc.enabled = cint(data.get("enabled", 1))
	doc.sort_order = cint(data.get("sort_order", 10))
	doc.flags.ignore_permissions = True
	doc.save()
	return {"ok": True, "name": doc.name}


@frappe.whitelist(methods=["POST"])
def test_razorpay_connection() -> dict:
	require_admin()
	return razorpay_service.test_connection()


@frappe.whitelist(methods=["POST"])
def create_razorpay_order(package_name: str) -> dict:
	require_access()
	return razorpay_service.create_order(package_name=cstr(package_name).strip())


@frappe.whitelist(methods=["POST"])
def verify_razorpay_payment(razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str) -> dict:
	require_access()
	return razorpay_service.verify_and_credit_payment(
		razorpay_order_id=cstr(razorpay_order_id).strip(),
		razorpay_payment_id=cstr(razorpay_payment_id).strip(),
		razorpay_signature=cstr(razorpay_signature).strip(),
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def razorpay_webhook() -> dict:
	"""Verifies Razorpay webhook X-Razorpay-Signature header and idempotently credits wallet."""
	raw_body = frappe.request.get_data() if getattr(frappe, "request", None) else b""
	sig = frappe.get_request_header("X-Razorpay-Signature") or ""
	creds = razorpay_service.get_razorpay_credentials(require_enabled=False)
	if not razorpay_service.verify_webhook_signature(raw_body, sig, creds["webhook_secret"]):
		frappe.throw(_("Invalid Razorpay webhook signature."), frappe.AuthenticationError)

	event = json.loads(raw_body.decode("utf-8") or "{}")
	ev_name = event.get("event")
	if ev_name in ("payment.captured", "order.paid"):
		pay_entity = (event.get("payload") or {}).get("payment", {}).get("entity", {})
		order_id = pay_entity.get("order_id")
		payment_id = pay_entity.get("id")
		if order_id and payment_id and frappe.db.exists("Chikku AI Payment Transaction", {"razorpay_order_id": order_id}):
			txn = frappe.get_doc("Chikku AI Payment Transaction", {"razorpay_order_id": order_id})
			if txn.status != "Paid & Credited":
				res = credit_service.apply_credit_entry(
					wallet_key=txn.wallet,
					entry_type="Razorpay Top-Up",
					credits_delta=flt(txn.credits_to_grant),
					user=txn.paid_by,
					amount_paid=flt(txn.amount),
					currency=txn.currency,
					reference_doctype="Chikku AI Payment Transaction",
					reference_name=txn.name,
					payment_order_id=order_id,
					idempotency_key=f"rzp::{payment_id}",
					notes=f"Razorpay webhook ({ev_name}) · Payment {payment_id}",
				)
				txn.db_set({"status": "Paid & Credited", "razorpay_payment_id": payment_id, "paid_on": frappe.utils.now_datetime()})
				return {"ok": True, "credited": True, "balance_after": res.get("balance_after")}
	return {"ok": True, "ignored": True}
