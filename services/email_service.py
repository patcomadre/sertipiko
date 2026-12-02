"""Certificate email delivery.

Two senders share one interface (polymorphism):
- BrevoEmailSender: the real Brevo transactional email API (free tier).
- SimulatedEmailSender: used when no EMAIL_API_KEY is set. It writes the
  message to data/processed/outbox/ instead of sending it, and fails for
  addresses on the reserved ".invalid" domain so the resend list can be
  demonstrated without a real bounce.
"""
import base64
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import requests

from config import BASE_DIR
from errors import EmailServiceError

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
TIMEOUT_SECONDS = 10
OUTBOX_DIR = BASE_DIR / "data" / "processed" / "outbox"


@dataclass
class EmailMessage:
    recipient: str
    recipient_name: str
    subject: str
    html: str
    attachment_name: str = ""
    attachment: bytes = b""


@dataclass
class SendResult:
    status: str      # 'sent' or 'simulated'
    provider: str
    message: str


class EmailSender:
    """Base class. Subclasses override send()."""

    provider = "none"

    def send(self, email: EmailMessage) -> SendResult:
        raise NotImplementedError


class BrevoEmailSender(EmailSender):
    provider = "brevo"

    def __init__(self, api_key: str, sender_email: str, sender_name: str):
        if not api_key or not sender_email:
            raise EmailServiceError("Brevo needs EMAIL_API_KEY and EMAIL_SENDER.")
        self._api_key = api_key
        self._sender = {"email": sender_email, "name": sender_name}

    def send(self, email: EmailMessage) -> SendResult:
        payload = {
            "sender": self._sender,
            "to": [{"email": email.recipient, "name": email.recipient_name}],
            "subject": email.subject,
            "htmlContent": email.html,
        }
        if email.attachment:
            payload["attachment"] = [{
                "name": email.attachment_name,
                "content": base64.b64encode(email.attachment).decode("ascii"),
            }]
        try:
            response = requests.post(
                BREVO_URL, json=payload, timeout=TIMEOUT_SECONDS,
                headers={"api-key": self._api_key, "accept": "application/json"},
            )
            response.raise_for_status()
        except requests.Timeout as exc:
            raise EmailServiceError("Email service timed out. Try resending later.") from exc
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else "?"
            if code == 429:
                raise EmailServiceError("Email daily limit reached (HTTP 429).") from exc
            raise EmailServiceError(f"Email service refused the message (HTTP {code}).") from exc
        except requests.RequestException as exc:
            raise EmailServiceError("Email service is unreachable.") from exc
        message_id = response.json().get("messageId", "")
        return SendResult("sent", self.provider, f"Brevo message {message_id}".strip())


class SimulatedEmailSender(EmailSender):
    provider = "simulated"

    def __init__(self, outbox_dir: Path | None = OUTBOX_DIR):
        self._outbox = Path(outbox_dir) if outbox_dir is not None else None

    def send(self, email: EmailMessage) -> SendResult:
        domain = email.recipient.rsplit("@", 1)[-1].lower()
        if domain.endswith(".invalid"):
            raise EmailServiceError(f"Mailbox unreachable: domain {domain} does not exist.")
        if self._outbox is None:  # seed script: log only, no files
            return SendResult("simulated", self.provider, "Simulated (seed data)")
        self._outbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = self._outbox / f"{stamp}_{email.recipient.replace('@', '_at_')}.txt"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"To: {email.recipient_name} <{email.recipient}>\n")
            fh.write(f"Subject: {email.subject}\n")
            fh.write(f"Attachment: {email.attachment_name} ({len(email.attachment)} bytes)\n\n")
            fh.write(email.html)
        return SendResult("simulated", self.provider, f"Written to outbox/{path.name}")


def build_sender(config: dict) -> EmailSender:
    """Pick the real sender when a key is configured, else the simulated one."""
    if config.get("EMAIL_API_KEY") and config.get("EMAIL_SENDER"):
        return BrevoEmailSender(
            config["EMAIL_API_KEY"], config["EMAIL_SENDER"],
            config.get("EMAIL_SENDER_NAME", "Sertipiko"),
        )
    return SimulatedEmailSender(OUTBOX_DIR)  # global read at call time (tests patch it)
