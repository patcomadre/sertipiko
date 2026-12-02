"""Small helpers shared by the page routes and the API."""
from flask import abort, current_app, g, request

from errors import NotFoundError
from services import repository
from services.database import get_db
from services.email_service import build_sender
from services.payment_service import HitPayGateway


def base_url() -> str:
    return current_app.config.get("APP_BASE_URL") or request.url_root.rstrip("/")


def output_dir() -> str:
    return current_app.config["CERT_OUTPUT_DIR"]


def email_sender():
    return build_sender(current_app.config)


def payment_gateway() -> HitPayGateway:
    return HitPayGateway(current_app.config.get("HITPAY_API_KEY", ""),
                         current_app.config.get("HITPAY_WEBHOOK_SALT", ""),
                         current_app.config.get("HITPAY_CURRENCY", "PHP"))


def owned_seminar(seminar_id: int) -> dict:
    """The seminar, if the signed-in organizer owns it; else 404 / 403."""
    try:
        seminar = repository.get_seminar(get_db(), seminar_id)
    except NotFoundError:
        abort(404)
    if not g.user.can_manage(seminar):
        abort(403)
    return seminar


def can_view_certificate(cert: dict) -> bool:
    user = g.get("user")
    if user is None:
        return False
    if user.role == "organizer":
        return cert["organizer_id"] == user.id
    return cert["email"].lower() == user.email.lower()


SAMPLE_CERT = {
    "id": 0, "code": "CERT-0000-SAMPLE-00", "full_name": "Juan dela Cruz", "email": "sample@example.com",
    "attended_minutes": 150, "attendance_pct": 100.0,
}


def apply_provider_status(conn, external_id: str, provider: dict) -> dict:
    """Record what HitPay itself reported for a payment request."""
    status = provider["status"].lower()
    if HitPayGateway.is_paid(status):
        return repository.mark_payment(conn, external_id, "paid", provider["method"], provider["reference"])
    if status in ("expired", "canceled", "inactive"):
        return repository.mark_payment(conn, external_id, "expired")
    if status == "failed":
        return repository.mark_payment(conn, external_id, "failed")
    return repository.get_payment(conn, external_id)
