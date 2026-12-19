"""Business AI Credit Wallet & Ledger service.

Uses row-level database locks (SELECT ... FOR UPDATE) and unique idempotency keys
so concurrent turns, retries, or Razorpay webhook + client-verify calls can never
double-credit or double-deduct a wallet.
"""

from __future__ import annotations

import math

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

WALLET_DOCTYPE = "Chikku AI Credit Wallet"
LEDGER_DOCTYPE = "Chikku AI Credit Ledger"


class InsufficientCreditsError(frappe.ValidationError):
	http_status_code = 402


def resolve_wallet_key(settings=None, user: str | None = None) -> str:
	if settings and settings.get("credit_scope") == "Per User" and user and user != "Guest":
		return f"USER::{user}"
	return "BUSINESS"


def get_or_create_wallet(wallet_key: str | None = None, settings=None, user: str | None = None):
	key = wallet_key or resolve_wallet_key(settings, user)
	if not frappe.db.exists(WALLET_DOCTYPE, key):
		doc = frappe.get_doc({
			"doctype": WALLET_DOCTYPE,
			"wallet_key": key,
			"wallet_type": "Per User" if key.startswith("USER::") else "Business Wallet",
			"user": user if key.startswith("USER::") else None,
			"credits_balance": 0.0,
			"total_credits_purchased": 0.0,
			"total_credits_used": 0.0,
			"low_balance_threshold": flt(settings.get("low_credit_threshold")) if settings else 50.0,
		})
		doc.flags.ignore_permissions = True
		doc.insert(ignore_permissions=True)
	return frappe.get_doc(WALLET_DOCTYPE, key)


def get_wallet_balance(settings=None, user: str | None = None) -> dict:
	if not frappe.db.exists("DocType", WALLET_DOCTYPE):
		return {"enabled": False, "balance": 0.0, "low_balance": False, "wallet_key": "BUSINESS"}
	key = resolve_wallet_key(settings, user)
	wallet = get_or_create_wallet(wallet_key=key, settings=settings, user=user)
	threshold = flt(wallet.low_balance_threshold or (settings.get("low_credit_threshold") if settings else 50))
	return {
		"enabled": bool(settings.get("credits_enabled")) if settings else True,
		"wallet_key": wallet.name,
		"wallet_type": wallet.wallet_type,
		"balance": round(flt(wallet.credits_balance), 2),
		"total_purchased": round(flt(wallet.total_credits_purchased), 2),
		"total_used": round(flt(wallet.total_credits_used), 2),
		"threshold": threshold,
		"low_balance": flt(wallet.credits_balance) <= threshold,
		"last_topup_on": str(wallet.last_topup_on) if wallet.last_topup_on else None,
	}


def check_sufficient_credits(settings, user: str | None = None):
	if not settings or not cint(settings.get("credits_enabled")):
		return
	if not frappe.db.exists("DocType", WALLET_DOCTYPE):
		return
	key = resolve_wallet_key(settings, user)
	wallet = get_or_create_wallet(wallet_key=key, settings=settings, user=user)
	min_needed = max(flt(settings.get("min_credits_per_turn") or 1.0), 0.01)
	if flt(wallet.credits_balance) < min_needed:
		frappe.throw(
			_("Insufficient AI credits (balance: {0}). Please top up business credits via Razorpay or ask your administrator.").format(
				round(flt(wallet.credits_balance), 2)
			),
			InsufficientCreditsError,
		)


def calculate_turn_credits(settings, input_tokens: int, output_tokens: int) -> float:
	if not settings or not cint(settings.get("credits_enabled")):
		return 0.0
	total_tokens = max(cint(input_tokens) + cint(output_tokens), 0)
	rate = flt(settings.get("credits_per_1k_tokens") or 1.0)
	minimum = flt(settings.get("min_credits_per_turn") or 1.0)
	raw = (total_tokens / 1000.0) * rate
	return round(max(minimum, math.ceil(raw * 100.0) / 100.0), 2)


def apply_credit_entry(
	*,
	wallet_key: str,
	entry_type: str,
	credits_delta: float,
	user: str | None = None,
	amount_paid: float = 0.0,
	currency: str | None = None,
	provider: str | None = None,
	model: str | None = None,
	tokens_used: int = 0,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	payment_order_id: str | None = None,
	idempotency_key: str | None = None,
	notes: str | None = None,
) -> dict:
	if not frappe.db.exists("DocType", WALLET_DOCTYPE):
		return {"skipped": True}
	if idempotency_key and frappe.db.exists(LEDGER_DOCTYPE, {"idempotency_key": idempotency_key}):
		existing = frappe.db.get_value(
			LEDGER_DOCTYPE,
			{"idempotency_key": idempotency_key},
			["name", "balance_after"],
			as_dict=True,
		)
		return {"duplicate": True, "ledger": existing.name, "balance_after": flt(existing.balance_after)}

	get_or_create_wallet(wallet_key=wallet_key, user=user)
	row = frappe.db.sql(
		f"""SELECT name, credits_balance, total_credits_purchased, total_credits_used
		FROM `tab{WALLET_DOCTYPE}` WHERE name=%s FOR UPDATE""",
		(wallet_key,),
		as_dict=True,
	)[0]

	delta = flt(credits_delta, 2)
	current = flt(row.credits_balance)
	# Consumption may never drive balance below 0; admin deductions also clamp cleanly or reject if negative grant
	if entry_type == "AI Usage" and delta < 0:
		new_balance = round(max(0.0, current + delta), 2)
		actual_delta = round(new_balance - current, 2)
	else:
		new_balance = round(current + delta, 2)
		if new_balance < 0:
			frappe.throw(_("Credit balance cannot become negative (current balance: {0}).").format(current))
		actual_delta = delta

	updates = {"credits_balance": new_balance}
	if actual_delta > 0 and entry_type in ("Razorpay Top-Up", "Admin Grant"):
		updates["total_credits_purchased"] = round(flt(row.total_credits_purchased) + actual_delta, 2)
		updates["last_topup_on"] = now_datetime()
	elif actual_delta < 0 and entry_type == "AI Usage":
		updates["total_credits_used"] = round(flt(row.total_credits_used) + abs(actual_delta), 2)

	frappe.db.set_value(WALLET_DOCTYPE, wallet_key, updates, update_modified=True)

	ledger = frappe.get_doc({
		"doctype": LEDGER_DOCTYPE,
		"wallet": wallet_key,
		"entry_type": entry_type,
		"credits_delta": actual_delta,
		"balance_after": new_balance,
		"amount_paid": flt(amount_paid),
		"currency": currency,
		"user": user or frappe.session.user,
		"provider": provider,
		"model": model,
		"tokens_used": cint(tokens_used),
		"reference_doctype": reference_doctype,
		"reference_name": reference_name,
		"payment_order_id": payment_order_id,
		"idempotency_key": idempotency_key,
		"notes": (notes or "")[:500],
	})
	ledger.flags.ignore_permissions = True
	ledger.insert(ignore_permissions=True)
	return {"duplicate": False, "ledger": ledger.name, "balance_after": new_balance, "delta": actual_delta}
