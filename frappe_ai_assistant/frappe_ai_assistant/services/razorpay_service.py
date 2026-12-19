"""Razorpay Payment Gateway Integration for AI Credits.

Design:
1. Key Secret & Webhook Secret are encrypted using Frappe Password storage and never sent to the browser.
2. Client requests an order (`create_order`) -> server creates a Razorpay Order (`POST /v1/orders`)
   with server-side package/pricing validation and logs `Chikku AI Payment Transaction` (`Created`).
3. Browser opens Razorpay Checkout (`https://checkout.razorpay.com/v1/checkout.js`) using Key ID + `order_id`.
4. Browser sends `razorpay_order_id`, `razorpay_payment_id`, `razorpay_signature` to `verify_payment` ->
   server verifies HMAC-SHA256 signature (`order_id|payment_id`) and idempotently credits wallet.
5. `razorpay_webhook` provides asynchronous server-to-server fallback verification via `X-Razorpay-Signature`.
"""

from __future__ import annotations

import hashlib
import hmac
import json

import frappe
import requests
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime
from frappe.utils.password import get_decrypted_password

from frappe_ai_assistant.frappe_ai_assistant import SETTINGS
from frappe_ai_assistant.frappe_ai_assistant.services.credits import apply_credit_entry, resolve_wallet_key

RAZORPAY_API_BASE = "https://api.razorpay.com/v1"
TXN_DOCTYPE = "Chikku AI Payment Transaction"
PKG_DOCTYPE = "Chikku AI Credit Package"


class RazorpayConfigError(frappe.ValidationError):
	pass


def get_razorpay_credentials(require_enabled: bool = True) -> dict:
	settings = frappe.get_cached_doc(SETTINGS)
	key_id = cstr(settings.get("razorpay_key_id")).strip()
	key_secret = get_decrypted_password(SETTINGS, SETTINGS, "razorpay_key_secret", raise_exception=False) or ""
	webhook_secret = get_decrypted_password(SETTINGS, SETTINGS, "razorpay_webhook_secret", raise_exception=False) or ""
	currency = cstr(settings.get("razorpay_currency") or "INR").strip().upper()
	enabled = bool(cint(settings.get("razorpay_enabled")))
	if require_enabled and not enabled:
		frappe.throw(_("Razorpay top-up is currently disabled in Chikku AI Settings."), RazorpayConfigError)
	if require_enabled and (not key_id or not key_secret):
		frappe.throw(_("Razorpay Key ID and Key Secret must be configured first."), RazorpayConfigError)
	return {
		"enabled": enabled,
		"mode": cstr(settings.get("razorpay_mode") or "Test"),
		"key_id": key_id,
		"key_secret": key_secret,
		"webhook_secret": webhook_secret,
		"currency": currency,
		"settings": settings,
	}


def compute_checkout_signature(order_id: str, payment_id: str, key_secret: str) -> str:
	msg = f"{order_id}|{payment_id}".encode("utf-8")
	return hmac.new(key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_checkout_signature(order_id: str, payment_id: str, signature: str, key_secret: str) -> bool:
	expected = compute_checkout_signature(order_id, payment_id, key_secret)
	return bool(signature) and hmac.compare_digest(expected, signature)


def verify_webhook_signature(raw_body: bytes | str, header_signature: str, webhook_secret: str) -> bool:
	if not webhook_secret or not header_signature:
		return False
	payload = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
	expected = hmac.new(webhook_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
	return hmac.compare_digest(expected, header_signature)


def test_connection() -> dict:
	creds = get_razorpay_credentials(require_enabled=False)
	if not creds["key_id"] or not creds["key_secret"]:
		return {"ok": False, "message": _("Razorpay Key ID and Key Secret are required.")}
	try:
		resp = requests.get(
			f"{RAZORPAY_API_BASE}/orders",
			params={"count": 1},
			auth=(creds["key_id"], creds["key_secret"]),
			timeout=15,
		)
		if resp.status_code == 200:
			return {"ok": True, "mode": creds["mode"], "message": _("Connected to Razorpay API successfully.")}
		err = ""
		try:
			err = resp.json().get("error", {}).get("description") or ""
		except Exception:
			pass
		return {"ok": False, "status_code": resp.status_code, "message": err or f"HTTP {resp.status_code}"}
	except requests.RequestException as e:
		return {"ok": False, "message": str(e)[:200]}


def create_order(*, package_name: str, user: str | None = None) -> dict:
	user = user or frappe.session.user
	creds = get_razorpay_credentials(require_enabled=True)
	pkg = frappe.db.get_value(
		PKG_DOCTYPE,
		{"name": package_name, "enabled": 1},
		["name", "package_name", "credits", "amount", "currency"],
		as_dict=True,
	)
	if not pkg:
		frappe.throw(_("Selected AI Credit Package is not available."))

	amount = flt(pkg.amount, 2)
	credits = flt(pkg.credits, 2)
	currency = cstr(pkg.currency or creds["currency"] or "INR").upper()
	amount_paise = cint(round(amount * 100))
	if amount_paise < 100 or credits <= 0:
		frappe.throw(_("Credit package amount must be at least 1.00 {0} and credits > 0.").format(currency))

	wallet_key = resolve_wallet_key(creds["settings"], user)
	receipt = f"cai_{frappe.generate_hash(length=12)}"
	payload = {
		"amount": amount_paise,
		"currency": currency,
		"receipt": receipt,
		"notes": {
			"wallet_key": wallet_key,
			"package_name": pkg.package_name,
			"credits": str(credits),
			"user": user,
		},
	}

	try:
		resp = requests.post(
			f"{RAZORPAY_API_BASE}/orders",
			auth=(creds["key_id"], creds["key_secret"]),
			json=payload,
			timeout=20,
		)
	except requests.RequestException as e:
		frappe.throw(_("Unable to reach Razorpay Orders API: {0}").format(str(e)[:200]))

	if resp.status_code >= 400:
		detail = resp.text[:300]
		try:
			detail = resp.json().get("error", {}).get("description") or detail
		except Exception:
			pass
		frappe.throw(_("Razorpay order creation failed: {0}").format(detail))

	order_data = resp.json()
	rzp_order_id = order_data["id"]

	txn = frappe.get_doc({
		"doctype": TXN_DOCTYPE,
		"wallet": wallet_key,
		"package": pkg.name,
		"credits_to_grant": credits,
		"amount": amount,
		"amount_paise": amount_paise,
		"currency": currency,
		"status": "Created",
		"razorpay_order_id": rzp_order_id,
		"paid_by": user,
		"notes": f"Package: {pkg.package_name}",
		"gateway_response_json": json.dumps(order_data, default=str)[:8000],
	})
	txn.flags.ignore_permissions = True
	txn.insert(ignore_permissions=True)

	user_doc = frappe.db.get_value("User", user, ["full_name", "email", "mobile_no"], as_dict=True) or frappe._dict()
	return {
		"transaction_id": txn.name,
		"order_id": rzp_order_id,
		"amount_paise": amount_paise,
		"amount": amount,
		"currency": currency,
		"key_id": creds["key_id"],
		"mode": creds["mode"],
		"package_name": pkg.package_name,
		"credits": credits,
		"prefill": {
			"name": user_doc.get("full_name") or user,
			"email": user_doc.get("email") or "",
			"contact": user_doc.get("mobile_no") or "",
		},
	}


def verify_and_credit_payment(
	*,
	razorpay_order_id: str,
	razorpay_payment_id: str,
	razorpay_signature: str,
	user: str | None = None,
) -> dict:
	creds = get_razorpay_credentials(require_enabled=True)
	txn_name = frappe.db.get_value(TXN_DOCTYPE, {"razorpay_order_id": razorpay_order_id}, "name")
	if not txn_name:
		frappe.throw(_("Payment transaction not found for order {0}.").format(razorpay_order_id))

	txn = frappe.get_doc(TXN_DOCTYPE, txn_name)
	if txn.status == "Paid & Credited":
		return {"ok": True, "already_credited": True, "transaction": txn.name}

	if not verify_checkout_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature, creds["key_secret"]):
		txn.db_set({"status": "Signature Mismatch", "razorpay_payment_id": razorpay_payment_id})
		frappe.throw(_("Razorpay payment signature verification failed."))

	credit_res = apply_credit_entry(
		wallet_key=txn.wallet,
		entry_type="Razorpay Top-Up",
		credits_delta=flt(txn.credits_to_grant),
		user=user or txn.paid_by,
		amount_paid=flt(txn.amount),
		currency=txn.currency,
		reference_doctype=TXN_DOCTYPE,
		reference_name=txn.name,
		payment_order_id=razorpay_order_id,
		idempotency_key=f"rzp::{razorpay_payment_id}",
		notes=f"Razorpay top-up ({txn.package or 'Custom'}) · Payment {razorpay_payment_id}",
	)
	txn.db_set({
		"status": "Paid & Credited",
		"razorpay_payment_id": razorpay_payment_id,
		"razorpay_signature": razorpay_signature,
		"paid_on": now_datetime(),
	})
	return {
		"ok": True,
		"transaction": txn.name,
		"credits_granted": flt(txn.credits_to_grant),
		"balance_after": credit_res.get("balance_after"),
	}
