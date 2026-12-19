"""Tests for NVIDIA provider payload, Business Credits ledger/gating, Razorpay HMAC flow, and Role permissions."""

from __future__ import annotations

import json
from unittest import mock

import frappe

from frappe_ai_assistant.frappe_ai_assistant.api import billing, chat
from frappe_ai_assistant.frappe_ai_assistant.providers.base import ProviderConfig
from frappe_ai_assistant.frappe_ai_assistant.providers.openai_compat import OpenAICompatAdapter
from frappe_ai_assistant.frappe_ai_assistant.security import access
from frappe_ai_assistant.frappe_ai_assistant.services import credits, razorpay_service

from .utils import ChikkuTestCase, as_user, settings_override


class TestNvidiaCreditsRazorpayRoles(ChikkuTestCase):
	def test_nvidia_adapter_payload_and_vision(self):
		cfg = ProviderConfig(
			name="nvidia-test",
			provider_type="NVIDIA",
			base_url="https://integrate.api.nvidia.com/v1",
			api_key="dummy-test-key",
			model="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
			supports_tools=False,
			supports_streaming=True,
			supports_vision=True,
			top_p=0.95,
			reasoning_budget=16384,
			default_max_tokens=65536,
		)
		adapter = OpenAICompatAdapter(cfg)
		captured = {}

		class FakeResp:
			status_code = 200
			headers = {}

			def iter_lines(self, decode_unicode=False):
				lines = [
					b'data: {"model":"nvidia/nemotron-3-nano-omni-30b-a3b-reasoning","choices":[{"delta":{"content":"A green valley"}}]}',
					b"",
					b'data: {"usage":{"prompt_tokens":120,"completion_tokens":30},"choices":[{"finish_reason":"stop"}]}',
					b"",
					b"data: [DONE]",
					b"",
				]
				for ln in lines:
					yield ln.decode("utf-8") if decode_unicode else ln

			def close(self):
				pass

		def fake_post(url, headers=None, data=None, stream=False, timeout=None):
			captured["url"] = url
			captured["headers"] = headers
			captured["payload"] = json.loads(data)
			captured["stream"] = stream
			return FakeResp()

		with mock.patch.object(adapter.session, "post", side_effect=fake_post):
			msgs = [
				{
					"role": "user",
					"content": [
						{"type": "text", "text": "What is in this image?"},
						{"type": "image_url", "image_url": {"url": "https://example.com/img.jpg"}},
					],
				}
			]
			deltas = []
			res = adapter.chat(msgs, max_tokens=65536, temperature=0.6, stream=True, on_delta=deltas.append)

		self.assertEqual(captured["url"], "https://integrate.api.nvidia.com/v1/chat/completions")
		self.assertEqual(captured["headers"]["Accept"], "text/event-stream")
		self.assertEqual(captured["payload"]["model"], "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
		self.assertEqual(captured["payload"]["reasoning_budget"], 16384)
		self.assertEqual(captured["payload"]["top_p"], 0.95)
		self.assertNotIn("stream_options", captured["payload"])
		self.assertEqual(res.text, "A green valley")
		self.assertEqual(res.input_tokens, 120)
		self.assertEqual(res.output_tokens, 30)

	def test_credit_wallet_atomic_deduction_idempotency_and_gating(self):
		wallet_key = "TEST-WALLET-CREDITS"
		if frappe.db.exists("Chikku AI Credit Wallet", wallet_key):
			for lg in frappe.get_all("Chikku AI Credit Ledger", filters={"wallet": wallet_key}, pluck="name"):
				frappe.delete_doc("Chikku AI Credit Ledger", lg, force=1, ignore_permissions=True)
			frappe.delete_doc("Chikku AI Credit Wallet", wallet_key, force=1, ignore_permissions=True)

		r1 = credits.apply_credit_entry(
			wallet_key=wallet_key,
			entry_type="Admin Grant",
			credits_delta=25.0,
			idempotency_key="test-grant-1",
			notes="Initial test credits",
		)
		self.assertEqual(r1["balance_after"], 25.0)
		# Idempotent replay must NOT double-credit
		r1_dup = credits.apply_credit_entry(
			wallet_key=wallet_key,
			entry_type="Admin Grant",
			credits_delta=25.0,
			idempotency_key="test-grant-1",
		)
		self.assertTrue(r1_dup["duplicate"])
		self.assertEqual(r1_dup["balance_after"], 25.0)

		r2 = credits.apply_credit_entry(
			wallet_key=wallet_key,
			entry_type="AI Usage",
			credits_delta=-10.5,
			tokens_used=2500,
			idempotency_key="test-usage-1",
		)
		self.assertEqual(r2["balance_after"], 14.5)

		with settings_override(credits_enabled=1, credit_scope="Business Wallet", min_credits_per_turn=1.0):
			orig_balance = frappe.db.get_value("Chikku AI Credit Wallet", "BUSINESS", "credits_balance") or 0.0
			frappe.db.set_value("Chikku AI Credit Wallet", "BUSINESS", "credits_balance", 0.0)
			try:
				with as_user(self.alice):
					with self.assertRaises(credits.InsufficientCreditsError):
						chat.send_message(text="Hello")
			finally:
				frappe.db.set_value("Chikku AI Credit Wallet", "BUSINESS", "credits_balance", orig_balance)

	def test_razorpay_order_signature_verification_and_webhook(self):
		secret = "rzp_test_secret_unit_123"
		wh_secret = "rzp_wh_secret_unit_456"
		pkg_name = "Test Razorpay Pack 100"
		if not frappe.db.exists("Chikku AI Credit Package", pkg_name):
			frappe.get_doc({
				"doctype": "Chikku AI Credit Package",
				"package_name": pkg_name,
				"credits": 100,
				"amount": 99,
				"currency": "INR",
				"enabled": 1,
			}).insert(ignore_permissions=True)

		with settings_override(
			razorpay_enabled=1,
			razorpay_mode="Test",
			razorpay_key_id="rzp_test_dummy_key",
			razorpay_currency="INR",
		), mock.patch(
			"frappe_ai_assistant.frappe_ai_assistant.services.razorpay_service.get_decrypted_password",
			side_effect=lambda dt, dn, field, **kw: secret if field == "razorpay_key_secret" else wh_secret,
		):
			mock_resp = mock.Mock()
			mock_resp.status_code = 200
			mock_resp.json.return_value = {"id": "order_UnitTest001", "amount": 9900, "currency": "INR"}

			with as_user("Administrator"), mock.patch(
				"frappe_ai_assistant.frappe_ai_assistant.services.razorpay_service.requests.post",
				return_value=mock_resp,
			):
				order = billing.create_razorpay_order(pkg_name)
				self.assertEqual(order["order_id"], "order_UnitTest001")
				self.assertEqual(order["amount_paise"], 9900)

				# Reject tampered signature
				with self.assertRaises(frappe.ValidationError):
					billing.verify_razorpay_payment("order_UnitTest001", "pay_UnitTest001", "bad-signature")

				# Accept valid HMAC-SHA256 signature and credit wallet idempotently
				valid_sig = razorpay_service.compute_checkout_signature("order_UnitTest001", "pay_UnitTest001", secret)
				before_bal = float(frappe.db.get_value("Chikku AI Credit Wallet", "BUSINESS", "credits_balance") or 0)
				ver = billing.verify_razorpay_payment("order_UnitTest001", "pay_UnitTest001", valid_sig)
				self.assertTrue(ver["ok"])
				self.assertEqual(ver["credits_granted"], 100.0)
				self.assertEqual(ver["balance_after"], round(before_bal + 100.0, 2))

				# Webhook signature helper test
				wh_body = b'{"event":"payment.captured"}'
				import hashlib, hmac
				wh_sig = hmac.new(wh_secret.encode(), wh_body, hashlib.sha256).hexdigest()
				self.assertTrue(razorpay_service.verify_webhook_signature(wh_body, wh_sig, wh_secret))
				self.assertFalse(razorpay_service.verify_webhook_signature(wh_body, "wrong", wh_secret))

	def test_role_creation_user_assignment_and_no_secret_leak(self):
		with as_user("Administrator"):
			res = billing.create_role("Chikku AI Auditor", grant_ai_access=1)
			self.assertTrue(res["ok"])
			self.assertTrue(frappe.db.exists("Role", "Chikku AI Auditor"))
			self.assertIn("Chikku AI Auditor", access.allowed_roles())

			upd = billing.update_user_roles(self.bob, ["Chikku AI User"])
			self.assertIn("Chikku AI User", upd["roles"])

			console = billing.get_admin_console()
			for p in console["providers"]:
				self.assertNotIn("api_key", p)
				self.assertIn("has_api_key", p)
			self.assertNotIn("razorpay_key_secret", console["settings"])
			self.assertNotIn("razorpay_webhook_secret", console["settings"])
