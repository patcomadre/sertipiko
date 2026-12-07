"""Sertipiko REST API (JSON). Every error uses one format: {"error": "..."}."""
from flask import Blueprint, current_app, g, jsonify, request, session

from errors import (AuthError, NotFoundError, PaymentServiceError, PermissionDeniedError,
                    SertipikoError, ValidationError)
from pipeline.run import run_pipeline
from services import certificate_service, repository
from services.certificate_codes import validate_code
from models.user import ROLES
from services.database import TABLES, count_rows, get_db
from web.auth import sign_in
from web.helpers import apply_provider_status, base_url, email_sender, output_dir, payment_gateway
from web.security import login_required

bp = Blueprint("api", __name__, url_prefix="/api")

PUBLIC_SEMINAR_FIELDS = ("id", "title", "speaker", "venue", "event_date", "duration_minutes",
                         "min_attendance_pct", "fee", "organizer_name", "organizer_org",
                         "attendee_count", "certificate_count")


def body() -> dict:
    """Parsed JSON body; a missing or broken body is a 400, not a crash."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data


def public_seminar(seminar: dict) -> dict:
    return {key: seminar[key] for key in PUBLIC_SEMINAR_FIELDS}


def own_seminar(seminar_id: int) -> dict:
    seminar = repository.get_seminar(get_db(), seminar_id)
    if not g.user.can_manage(seminar):
        raise PermissionDeniedError("You do not organize this seminar.")
    return seminar


def own_attendee(attendee_id: int) -> dict:
    attendee = repository.get_attendee(get_db(), attendee_id)
    own_seminar(attendee["seminar_id"])
    return attendee


@bp.errorhandler(SertipikoError)
def handle_known_error(exc: SertipikoError):
    payload = {"error": exc.message}
    if getattr(exc, "field", None):
        payload["field"] = exc.field
    return jsonify(payload), exc.status_code


# -------------------------------------------------------------------- auth

@bp.post("/auth/login")
def api_login():
    data = body()
    user = repository.get_user_by_email(get_db(), str(data.get("email", "")))
    if user is None or not user.check_password(str(data.get("password", ""))):
        raise AuthError("Wrong email or password.")
    sign_in(user)
    return jsonify(user=user.to_dict())


@bp.post("/auth/logout")
def api_logout():
    session.clear()
    return "", 204


@bp.post("/users")
def api_register():
    user_id = repository.create_user(get_db(), body())
    return jsonify(user=repository.get_user(get_db(), user_id).to_dict()), 201


@bp.get("/me")
@login_required()
def api_me():
    return jsonify(user=g.user.to_dict())


# ---------------------------------------------------------------- seminars

@bp.get("/seminars")
def api_seminars():
    conn = get_db()
    user = g.get("user")
    if request.args.get("mine") == "1" and user is not None and user.role == "organizer":
        rows = repository.list_seminars(conn, organizer_id=user.id)
    else:
        rows = repository.list_seminars(conn)
    return jsonify(seminars=[public_seminar(s) for s in rows], count=len(rows))


@bp.post("/seminars")
@login_required("organizer")
def api_seminar_create():
    seminar_id = repository.create_seminar(get_db(), g.user.id, body())
    return jsonify(seminar=public_seminar(repository.get_seminar(get_db(), seminar_id))), 201


@bp.get("/seminars/<int:seminar_id>")
def api_seminar_get(seminar_id):
    return jsonify(seminar=public_seminar(repository.get_seminar(get_db(), seminar_id)))


@bp.put("/seminars/<int:seminar_id>")
@login_required("organizer")
def api_seminar_update(seminar_id):
    own_seminar(seminar_id)
    repository.update_seminar(get_db(), seminar_id, body())
    certificate_service.invalidate_pdfs(output_dir(), seminar_id)
    return jsonify(seminar=public_seminar(repository.get_seminar(get_db(), seminar_id)))


@bp.delete("/seminars/<int:seminar_id>")
@login_required("organizer")
def api_seminar_delete(seminar_id):
    own_seminar(seminar_id)
    repository.delete_seminar(get_db(), seminar_id)
    return "", 204


@bp.get("/seminars/<int:seminar_id>/template")
@login_required("organizer")
def api_template_get(seminar_id):
    own_seminar(seminar_id)
    return jsonify(template=repository.get_template(get_db(), seminar_id))


@bp.put("/seminars/<int:seminar_id>/template")
@login_required("organizer")
def api_template_update(seminar_id):
    own_seminar(seminar_id)
    repository.save_template(get_db(), seminar_id, body())
    certificate_service.invalidate_pdfs(output_dir(), seminar_id)
    return jsonify(template=repository.get_template(get_db(), seminar_id))


# --------------------------------------------------------------- attendees

@bp.get("/seminars/<int:seminar_id>/attendees")
@login_required("organizer")
def api_attendees(seminar_id):
    own_seminar(seminar_id)
    rows = repository.list_attendees(get_db(), seminar_id)
    return jsonify(attendees=rows, count=len(rows))


@bp.post("/seminars/<int:seminar_id>/attendees")
@login_required("organizer")
def api_attendee_create(seminar_id):
    own_seminar(seminar_id)
    attendee_id = repository.add_attendee(get_db(), seminar_id, body())
    return jsonify(attendee=repository.get_attendee(get_db(), attendee_id)), 201


@bp.get("/attendees/<int:attendee_id>")
@login_required("organizer")
def api_attendee_get(attendee_id):
    return jsonify(attendee=own_attendee(attendee_id))


@bp.put("/attendees/<int:attendee_id>")
@login_required("organizer")
def api_attendee_update(attendee_id):
    attendee = own_attendee(attendee_id)
    repository.update_attendee(get_db(), attendee_id, body())
    certificate_service.invalidate_pdfs(output_dir(), attendee["seminar_id"])
    return jsonify(attendee=repository.get_attendee(get_db(), attendee_id))


@bp.delete("/attendees/<int:attendee_id>")
@login_required("organizer")
def api_attendee_delete(attendee_id):
    own_attendee(attendee_id)
    repository.delete_attendee(get_db(), attendee_id)
    return "", 204


# ------------------------------------------------------------ certificates

@bp.get("/certificates")
@login_required()
def api_certificates():
    conn = get_db()
    seminar_id = request.args.get("seminar_id", type=int)
    if g.user.role == "organizer":
        rows = repository.list_certificates(conn, seminar_id=seminar_id, organizer_id=g.user.id)
    else:
        rows = repository.list_certificates(conn, seminar_id=seminar_id, email=g.user.email)
    keep = ("code", "full_name", "email", "title", "event_date", "attendance_pct", "issued_at",
            "delivery_status", "seminar_id")
    return jsonify(certificates=[{k: r[k] for k in keep} for r in rows], count=len(rows))


@bp.get("/certificates/<code>")
def api_certificate_verify(code):
    """Public verification: anyone holding a code can check it (no email shown)."""
    clean = validate_code(code)  # 400 on bad format / checksum
    cert = repository.get_certificate(get_db(), clean)  # 404 if unknown
    return jsonify(valid=True, certificate={
        "code": cert["code"], "full_name": cert["full_name"], "seminar": cert["title"],
        "event_date": cert["event_date"], "organizer": cert["organizer_org"] or cert["organizer_name"],
        "attendance_pct": cert["attendance_pct"], "issued_at": cert["issued_at"],
    })


@bp.post("/seminars/<int:seminar_id>/deliveries")
@login_required("organizer")
def api_send(seminar_id):
    own_seminar(seminar_id)
    mode = str(body().get("mode", "all"))
    if mode not in ("all", "failed"):
        raise ValidationError("mode must be 'all' (not yet delivered) or 'failed' (resend list).", "mode")
    conn = get_db()
    certs = repository.resend_list(conn, seminar_id) if mode == "failed" else repository.undelivered(conn, seminar_id)
    summary = certificate_service.deliver(conn, certs, email_sender(), base_url(), output_dir())
    return jsonify(mode=mode, attempted=len(certs), **summary)


@bp.get("/seminars/<int:seminar_id>/resend-list")
@login_required("organizer")
def api_resend_list(seminar_id):
    """Certificates whose last email failed, so the organizer can fix the address and resend."""
    own_seminar(seminar_id)
    rows = repository.resend_list(get_db(), seminar_id)
    items = [{"attendee_id": c["attendee_id"], "full_name": c["full_name"], "email": c["email"],
              "code": c["code"]} for c in rows]
    return jsonify(seminar_id=seminar_id, resend_list=items, count=len(items))


@bp.get("/deliveries")
@login_required("organizer")
def api_deliveries():
    status = request.args.get("status")
    if status is not None and status not in ("sent", "simulated", "failed"):
        raise ValidationError("status must be sent, simulated or failed.", "status")
    rows = repository.list_deliveries(get_db(), seminar_id=request.args.get("seminar_id", type=int),
                                      status=status, organizer_id=g.user.id)
    return jsonify(deliveries=rows, count=len(rows))


# ---------------------------------------------------------------- pipeline

@bp.get("/pipeline/runs")
@login_required("organizer")
def api_runs():
    rows = repository.list_runs(get_db(), organizer_id=g.user.id)
    return jsonify(runs=rows, count=len(rows))


@bp.get("/pipeline/runs/<int:run_id>")
@login_required("organizer")
def api_run(run_id):
    run = repository.get_run(get_db(), run_id)
    if run.get("organizer_id") != g.user.id:
        raise PermissionDeniedError("This run belongs to another organizer.")
    return jsonify(run=run)


@bp.post("/pipeline/runs")
@login_required("organizer")
def api_run_create():
    data = body()
    try:
        seminar_id = int(data.get("seminar_id"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("seminar_id must be a number.", "seminar_id") from exc
    csv_text = data.get("csv_text")
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ValidationError("csv_text must contain the CSV file's text.", "csv_text")
    own_seminar(seminar_id)
    certificate_service.invalidate_pdfs(output_dir(), seminar_id)
    result = run_pipeline(get_db(), seminar_id, text=csv_text, source_name=str(data.get("source_name", "api.csv")),
                          triggered_by=f"api:{g.user.email}", output_dir=output_dir(), base_url=base_url(),
                          render_pdfs=bool(data.get("render_pdfs", False)))
    return jsonify(run=result), (201 if result["status"] == "done" else 422)


# ---------------------------------------------------------------- stats

@bp.get("/stats")
def api_stats():
    """Sample-data check: users per role and records per table (counts only, no personal data)."""
    conn = get_db()
    users_per_role = {}
    for role in ROLES:
        users_per_role[role] = conn.execute("SELECT COUNT(*) FROM users WHERE role = ?", (role,)).fetchone()[0]
    records_per_table = {table: count_rows(conn, table) for table in TABLES}
    return jsonify(users_per_role=users_per_role, records_per_table=records_per_table)


# ---------------------------------------------------------------- payments

@bp.get("/payments/status")
def api_payment_status():
    gateway = payment_gateway()
    return jsonify(provider="hitpay", enabled=gateway.enabled, mode=gateway.mode,
                   message="Sandbox: no real money moves." if gateway.enabled
                   else "Online payment is switched off (no HitPay sandbox key configured).")


@bp.get("/payments")
@login_required()
def api_payments():
    conn = get_db()
    if g.user.role == "organizer":
        rows = repository.list_payments(conn, organizer_id=g.user.id)
    else:
        rows = repository.list_payments(conn, email=g.user.email)
    return jsonify(payments=rows, count=len(rows))


@bp.post("/payments/hitpay/webhook")
def api_hitpay_webhook():
    """HitPay event webhook (payment_request.completed / .failed)."""
    gateway = payment_gateway()
    raw = request.get_data()  # the signature covers the exact bytes HitPay sent
    if not gateway.verify_webhook(raw, request.headers.get("Hitpay-Signature")):
        return jsonify(error="Invalid signature."), 401
    data = request.get_json(silent=True) or {}
    conn = get_db()
    payment = None
    external_id = str(data.get("reference_number", ""))
    if external_id:
        try:
            payment = repository.get_payment(conn, external_id)
        except NotFoundError:
            payment = None
    if payment is None:
        # Events we did not start (for example charge.created) are acknowledged and ignored.
        return jsonify(ignored=True), 200
    # Double-check with HitPay's API instead of trusting the body alone.
    try:
        status = gateway.get_status(payment["invoice_id"] or str(data.get("id", "")))
    except PaymentServiceError as exc:
        current_app.logger.warning("Webhook confirm failed: %s", exc.message)
        return jsonify(error=exc.message), 502
    payment = apply_provider_status(conn, external_id, status)
    return jsonify(status=payment["status"], external_id=external_id)
