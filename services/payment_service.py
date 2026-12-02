"""Xendit test-mode payments for seminar fees.

Rules followed (requirements section 8):
- The amount always comes from our database, never from the browser.
- The user pays on Xendit's hosted checkout, so card / e-wallet details never
  touch our server.
- A fee is marked paid only after Xendit confirms it: either the webhook
  (verified with the x-callback-token header) or our server asking Xendit for
  the invoice status. The browser redirect alone proves nothing.
"""
import hmac

import requests

from errors import PaymentServiceError

XENDIT_INVOICE_URL = "https://api.xendit.co/v2/invoices"
TIMEOUT_SECONDS = 10
PAID_STATUSES = {"PAID", "SETTLED"}


class XenditGateway:
    provider = "xendit"

    def __init__(self, secret_key: str, webhook_token: str = ""):
        self._secret_key = secret_key
        self._webhook_token = webhook_token

    @property
    def enabled(self) -> bool:
        return bool(self._secret_key)

    @property
    def mode(self) -> str:
        if not self._secret_key:
            return "off"
        return "test" if self._secret_key.startswith("xnd_development_") else "live-key-rejected"

    def _require_test_key(self) -> None:
        if not self.enabled:
            raise PaymentServiceError("Online payment is not switched on (no Xendit test key).")
        if self.mode != "test":
            raise PaymentServiceError("Only Xendit TEST keys (xnd_development_...) are allowed.")

    def create_invoice(self, external_id: str, amount: float, description: str,
                       payer_email: str, success_url: str, failure_url: str) -> dict:
        self._require_test_key()
        if amount <= 0:
            raise PaymentServiceError("Amount must be more than zero.")
        payload = {
            "external_id": external_id,
            "amount": round(amount, 2),
            "currency": "PHP",
            "description": description,
            "payer_email": payer_email,
            "success_redirect_url": success_url,
            "failure_redirect_url": failure_url,
            "invoice_duration": 86400,
        }
        try:
            response = requests.post(
                XENDIT_INVOICE_URL, json=payload, auth=(self._secret_key, ""),
                timeout=TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise PaymentServiceError("Xendit is unavailable. Please try again in a minute.") from exc
        data = response.json()
        return {"invoice_id": data["id"], "invoice_url": data["invoice_url"], "status": data["status"]}

    def get_invoice(self, invoice_id: str) -> dict:
        self._require_test_key()
        try:
            response = requests.get(
                f"{XENDIT_INVOICE_URL}/{invoice_id}", auth=(self._secret_key, ""),
                timeout=TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise PaymentServiceError("Could not confirm the payment with Xendit.") from exc
        data = response.json()
        return {
            "status": data.get("status", ""),
            "method": data.get("payment_channel") or data.get("payment_method") or "",
            "reference": data.get("id", invoice_id),
            "external_id": data.get("external_id", ""),
            "amount": data.get("amount", 0),
        }

    def verify_webhook(self, token_header: str | None) -> bool:
        """Constant-time comparison of Xendit's callback token."""
        if not self._webhook_token or not token_header:
            return False
        return hmac.compare_digest(self._webhook_token, token_header)

    @staticmethod
    def is_paid(status: str) -> bool:
        return status.upper() in PAID_STATUSES
