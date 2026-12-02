"""HitPay sandbox payments for seminar fees.

Rules followed (requirements section 8):
- Sandbox only: this client only ever talks to api.sandbox.hit-pay.com, so no
  real money can move even if a production key is pasted by mistake.
- The amount always comes from our database, never from the browser.
- The user pays on HitPay's hosted checkout, so card / e-wallet details never
  touch our server.
- A fee is marked paid only after HitPay confirms it: the webhook body must
  carry a valid Hitpay-Signature (HMAC-SHA256 with our webhook salt), and the
  server then asks HitPay for the payment request status itself. The browser
  redirect alone proves nothing.
"""
import hashlib
import hmac

import requests

from errors import PaymentServiceError

SANDBOX_API = "https://api.sandbox.hit-pay.com/v1/payment-requests"
TIMEOUT_SECONDS = 10
PAID_STATUSES = {"completed"}


class HitPayGateway:
    provider = "hitpay"

    def __init__(self, api_key: str, webhook_salt: str = "", currency: str = "PHP"):
        self._api_key = api_key
        self._webhook_salt = webhook_salt
        self._currency = currency

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    @property
    def mode(self) -> str:
        return "sandbox" if self.enabled else "off"

    def _headers(self) -> dict:
        if not self.enabled:
            raise PaymentServiceError("Online payment is not switched on (no HitPay sandbox key).")
        return {"X-BUSINESS-API-KEY": self._api_key, "X-Requested-With": "XMLHttpRequest"}

    def create_checkout(self, reference: str, amount: float, purpose: str, email: str, name: str,
                        redirect_url: str) -> dict:
        """Create a HitPay payment request and return its id and hosted checkout URL."""
        headers = self._headers()
        if amount <= 0:
            raise PaymentServiceError("Amount must be more than zero.")
        form = {
            "amount": f"{amount:.2f}",
            "currency": self._currency,
            "reference_number": reference,
            "purpose": purpose[:255],
            "email": email,
            "name": name,
            "redirect_url": redirect_url,
        }
        try:
            response = requests.post(SANDBOX_API, data=form, headers=headers, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = ""
            if exc.response is not None:
                try:
                    detail = exc.response.json().get("message", "")
                except ValueError:
                    detail = ""
            raise PaymentServiceError(f"HitPay refused the payment request. {detail}".strip()) from exc
        except requests.RequestException as exc:
            raise PaymentServiceError("HitPay is unavailable. Please try again in a minute.") from exc
        data = response.json()
        return {"invoice_id": data["id"], "invoice_url": data["url"], "status": data.get("status", "pending")}

    def get_status(self, request_id: str) -> dict:
        """Ask HitPay directly what happened to a payment request."""
        headers = self._headers()
        try:
            response = requests.get(f"{SANDBOX_API}/{request_id}", headers=headers, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise PaymentServiceError("Could not confirm the payment with HitPay.") from exc
        data = response.json()
        payments = data.get("payments") or []
        paid = next((p for p in payments if p.get("status") == "succeeded"), payments[0] if payments else {})
        return {
            "status": str(data.get("status", "")),
            "method": str(paid.get("payment_type", "")).upper(),
            "reference": str(paid.get("id") or data.get("id", request_id)),
            "external_id": str(data.get("reference_number", "")),
            "amount": data.get("amount", 0),
        }

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        """Hitpay-Signature must equal HMAC-SHA256(salt, raw body), compared in constant time."""
        if not self._webhook_salt or not signature:
            return False
        expected = hmac.new(self._webhook_salt.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    @staticmethod
    def is_paid(status: str) -> bool:
        return status.lower() in PAID_STATUSES
