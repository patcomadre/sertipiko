"""HTML pages for organizers, participants and the public verification page."""
import secrets
from io import BytesIO

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template,
                   request, send_file, url_for)

from config import BASE_DIR
from models import Seminar, attendance_distribution
from errors import (CertificateCodeError, NotFoundError, PaymentServiceError, QRServiceError,
                    SertipikoError)
from pipeline.acquire import decode_upload
from pipeline.run import run_pipeline
from services import attendee_export, certificate_service, repository, signature_image
from services.certificate_codes import validate_code
from services.database import count_rows, get_db
from services.pdf_renderer import render_certificate
from services.template_renderer import PLACEHOLDERS
from web.helpers import (SAMPLE_CERT, apply_provider_status, base_url, can_view_certificate, email_sender, output_dir,
                         owned_seminar, payment_gateway)
from web.security import login_required

bp = Blueprint("pages", __name__)


# ------------------------------------------------------------------ public

@bp.route("/")
def index():
    conn = get_db()
    stats = {
        "seminars": count_rows(conn, "seminars"),
        "certificates": count_rows(conn, "certificates"),
        "deliveries": count_rows(conn, "deliveries"),
    }
    return render_template("index.html", stats=stats)


@bp.route("/verify")
def verify_form():
    code = request.args.get("code", "").strip()
    if code:
        return redirect(url_for("pages.verify", code=code.upper().replace(" ", "")))
    return render_template("verify.html", result=None, code="", error=None)


@bp.route("/verify/<code>")
def verify(code):
    try:
        clean = validate_code(code)
        cert = repository.get_certificate(get_db(), clean)
    except CertificateCodeError as exc:
        return render_template("verify.html", result=None, code=code, error=exc.message), 400
    except NotFoundError:
        return render_template("verify.html", result=None, code=code,
                               error="No certificate has this code. It may be fake or withdrawn."), 404
    return render_template("verify.html", result=cert, code=clean, error=None)


@bp.route("/pipeline")
def pipeline_page():
    conn = get_db()
    user = g.get("user")
    organizer_id = user.id if user and user.role == "organizer" else None
    runs = repository.list_runs(conn, organizer_id=organizer_id, limit=15)
    run_id = request.args.get("run", type=int)
    selected = None
    if run_id:
        try:
            selected = repository.get_run(conn, run_id)
        except NotFoundError:
            abort(404)
    elif runs:
        selected = repository.get_run(conn, runs[0]["id"])
    show_rows = bool(selected and organizer_id and selected.get("organizer_id") == organizer_id)
    return render_template("pipeline.html", runs=runs, selected=selected, show_rows=show_rows)


@bp.route("/architecture")
def architecture():
    html = (BASE_DIR / "docs" / "architecture.html").read_text(encoding="utf-8")
    return Response(html, mimetype="text/html")


@bp.route("/compare")
def compare():
    shots = {name: (BASE_DIR / "static" / "compare" / f"{name}.png").exists()
             for name in ("slop-desktop", "engineered-desktop", "slop-phone", "engineered-phone")}
    return render_template("compare.html", shots=shots)


@bp.route("/healthz")
def healthz():
    """Render's health check: the web app answers AND the database answers.

    Render calls this path (render.yaml: healthCheckPath). A 503 tells Render the
    service is unhealthy, so a deploy whose database is unreachable never goes live.
    """
    try:
        get_db().execute("SELECT 1").fetchone()
    except Exception as exc:  # SQLite and PostgreSQL raise different error classes
        current_app.logger.error("Health check failed: database unavailable (%s)", exc)
        return {"status": "error", "database": "unavailable"}, 503
    return {"status": "ok", "database": "ok"}


# --------------------------------------------------------------- dashboard

@bp.route("/dashboard")
@login_required()
def dashboard():
    conn = get_db()
    if g.user.role == "organizer":
        seminars = repository.list_seminars(conn, organizer_id=g.user.id)
        failed = repository.list_deliveries(conn, status="failed", organizer_id=g.user.id, limit=500)
        totals = {
            "seminars": len(seminars),
            "attendees": sum(s["attendee_count"] for s in seminars),
            "certificates": sum(s["certificate_count"] for s in seminars),
            "failed": len({d["certificate_id"] for d in failed}),
        }
        return render_template("dashboard_organizer.html", seminars=seminars, totals=totals)
    registrations = repository.registrations_for(conn, g.user.email)
    return render_template("dashboard_participant.html", registrations=registrations,
                           payments=repository.list_payments(conn, email=g.user.email))


# ---------------------------------------------------------------- seminars

@bp.route("/seminars")
def seminars():
    return render_template("seminars.html", seminars=repository.list_seminars(get_db()))


@bp.route("/seminars/new", methods=["GET", "POST"])
@login_required("organizer")
def seminar_new():
    form, errors = {"min_attendance_pct": 80, "fee": 0}, {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            seminar_id = repository.create_seminar(get_db(), g.user.id, form)
        except SertipikoError as exc:
            errors[getattr(exc, "field", None) or "title"] = exc.message
        else:
            flash("Seminar created. Next: import the attendance CSV.", "success")
            return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    return render_template("seminar_form.html", form=form, errors=errors, seminar=None), (400 if errors else 200)


@bp.route("/seminars/<int:seminar_id>")
def seminar_detail(seminar_id):
    conn = get_db()
    try:
        seminar = repository.get_seminar(conn, seminar_id)
    except NotFoundError:
        abort(404)
    user = g.get("user")
    if user is None or not user.can_manage(seminar):
        joined = None
        if user is not None:
            joined = next((r for r in repository.registrations_for(conn, user.email)
                           if r["seminar_id"] == seminar_id), None)
        return render_template("seminar_public.html", seminar=seminar, joined=joined,
                               payments_on=payment_gateway().enabled)
    attendees = repository.list_attendees(conn, seminar_id)
    return render_template(
        "seminar_detail.html", seminar=seminar, attendees=attendees,
        template=repository.get_template(conn, seminar_id),
        deliveries=repository.list_deliveries(conn, seminar_id=seminar_id, limit=50),
        resend=repository.resend_list(conn, seminar_id),
        undelivered=len(repository.undelivered(conn, seminar_id)),
        runs=repository.list_runs(conn, seminar_id=seminar_id, limit=5),
        email_mode=email_sender().provider,
        distribution=attendance_distribution([a["attended_minutes"] for a in attendees], Seminar.from_row(seminar)),
    )


@bp.route("/seminars/<int:seminar_id>/edit", methods=["GET", "POST"])
@login_required("organizer")
def seminar_edit(seminar_id):
    seminar = owned_seminar(seminar_id)
    form, errors = dict(seminar), {}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            repository.update_seminar(get_db(), seminar_id, form)
        except SertipikoError as exc:
            errors[getattr(exc, "field", None) or "title"] = exc.message
        else:
            certificate_service.invalidate_pdfs(output_dir(), seminar_id)
            flash("Seminar updated. Certificates were re-checked against the new rule.", "success")
            return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    return render_template("seminar_form.html", form=form, errors=errors, seminar=seminar), (400 if errors else 200)


@bp.route("/seminars/<int:seminar_id>/delete", methods=["POST"])
@login_required("organizer")
def seminar_delete(seminar_id):
    seminar = owned_seminar(seminar_id)
    repository.delete_seminar(get_db(), seminar_id)
    certificate_service.invalidate_pdfs(output_dir(), seminar_id)
    flash(f"Deleted “{seminar['title']}” and its attendees and certificates.", "success")
    return redirect(url_for("pages.dashboard"))


@bp.route("/seminars/<int:seminar_id>/template", methods=["GET", "POST"])
@login_required("organizer")
def template_edit(seminar_id):
    seminar = owned_seminar(seminar_id)
    conn = get_db()
    saved = repository.get_template(conn, seminar_id)
    form, errors = saved, {}
    if request.method == "POST":
        form = {**request.form.to_dict(), "signature_png": saved["signature_png"]}
        upload = request.files.get("signature")
        try:
            # Check the image before saving anything, so a bad file saves nothing.
            new_signature = (signature_image.prepare_signature(upload.read())
                             if upload is not None and upload.filename else None)
            repository.save_template(conn, seminar_id, form)
            if new_signature is not None:
                repository.save_signature(conn, seminar_id, new_signature)
            elif request.form.get("remove_signature") == "1":
                repository.save_signature(conn, seminar_id, "")
        except SertipikoError as exc:
            errors[getattr(exc, "field", None) or "body"] = exc.message
        else:
            certificate_service.invalidate_pdfs(output_dir(), seminar_id)
            flash("Template saved.", "success")
            return redirect(url_for("pages.template_edit", seminar_id=seminar_id))
    return render_template("template_form.html", seminar=seminar, form=form, errors=errors,
                           placeholders=PLACEHOLDERS), (400 if errors else 200)


def _preview_qr(_url: str) -> bytes:
    """The sample code is not a real certificate, so the preview shows the QR placeholder."""
    raise QRServiceError("Preview has no real code.")


@bp.route("/seminars/<int:seminar_id>/template/preview.pdf")
@login_required("organizer")
def template_preview(seminar_id):
    seminar = owned_seminar(seminar_id)
    template = repository.get_template(get_db(), seminar_id)
    sample = {**SAMPLE_CERT, **seminar, **template, "seminar_id": seminar_id,
              "organizer_org": seminar["organizer_org"], "organizer_name": seminar["organizer_name"]}
    data = repository.certificate_render_data(sample, base_url())
    try:
        pdf = render_certificate(data, fetch_qr=_preview_qr)
    except SertipikoError as exc:
        flash(f"Preview failed: {exc.message}", "error")
        return redirect(url_for("pages.template_edit", seminar_id=seminar_id))
    return send_file(BytesIO(pdf), mimetype="application/pdf", download_name="preview.pdf")


# --------------------------------------------------------------- attendees

@bp.route("/seminars/<int:seminar_id>/import", methods=["POST"])
@login_required("organizer")
def import_csv(seminar_id):
    owned_seminar(seminar_id)
    upload = request.files.get("csv_file")
    if upload is None or upload.filename == "":
        flash("Choose a CSV file first.", "error")
        return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    if not upload.filename.lower().endswith(".csv"):
        flash("Only .csv files are accepted. In Excel use File → Save As → CSV.", "error")
        return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    try:
        text = decode_upload(upload.read())
    except SertipikoError as exc:
        flash(exc.message, "error")
        return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    certificate_service.invalidate_pdfs(output_dir(), seminar_id)
    result = run_pipeline(get_db(), seminar_id, text=text, source_name=upload.filename,
                          triggered_by=f"web:{g.user.email}", output_dir=output_dir(), base_url=base_url(),
                          render_pdfs=request.form.get("render_pdfs") == "1")
    if result["status"] == "done":
        flash(f"Imported {result['records_out']} attendee(s); {result['stats'].get('certificates_issued', 0)} "
              f"certificate(s) ready; {result['rejected']} row(s) rejected.", "success")
    else:
        flash(f"Import failed: {result['error']}", "error")
    return redirect(url_for("pages.pipeline_page", run=result["run_id"]))


@bp.route("/seminars/<int:seminar_id>/attendees", methods=["POST"])
@login_required("organizer")
def attendee_add(seminar_id):
    owned_seminar(seminar_id)
    try:
        repository.add_attendee(get_db(), seminar_id, request.form.to_dict())
    except SertipikoError as exc:
        flash(exc.message, "error")
    else:
        flash("Attendee added.", "success")
    return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id) + "#attendees")


@bp.route("/attendees/<int:attendee_id>/edit", methods=["GET", "POST"])
@login_required("organizer")
def attendee_edit(attendee_id):
    conn = get_db()
    try:
        attendee = repository.get_attendee(conn, attendee_id)
    except NotFoundError:
        abort(404)
    seminar = owned_seminar(attendee["seminar_id"])
    form, error = attendee, None
    if request.method == "POST":
        form = {**attendee, **request.form.to_dict()}
        try:
            repository.update_attendee(conn, attendee_id, request.form.to_dict())
        except SertipikoError as exc:
            error = exc.message
        else:
            certificate_service.invalidate_pdfs(output_dir(), seminar["id"])
            flash("Attendee updated.", "success")
            return redirect(url_for("pages.seminar_detail", seminar_id=seminar["id"]) + "#attendees")
    return render_template("attendee_form.html", form=form, seminar=seminar, error=error), (400 if error else 200)


@bp.route("/attendees/<int:attendee_id>/delete", methods=["POST"])
@login_required("organizer")
def attendee_delete(attendee_id):
    conn = get_db()
    try:
        attendee = repository.get_attendee(conn, attendee_id)
    except NotFoundError:
        abort(404)
    owned_seminar(attendee["seminar_id"])
    repository.delete_attendee(conn, attendee_id)
    flash(f"Removed {attendee['full_name']}.", "success")
    return redirect(url_for("pages.seminar_detail", seminar_id=attendee["seminar_id"]) + "#attendees")


# ------------------------------------------------------------ certificates

@bp.route("/seminars/<int:seminar_id>/send", methods=["POST"])
@login_required("organizer")
def send_certificates(seminar_id):
    owned_seminar(seminar_id)
    conn = get_db()
    only_failed = request.form.get("mode") == "failed"
    certs = repository.resend_list(conn, seminar_id) if only_failed else repository.undelivered(conn, seminar_id)
    if not certs:
        flash("Nothing to send: every certificate has already been delivered.", "info")
        return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id) + "#delivery")
    summary = certificate_service.deliver(conn, certs, email_sender(), base_url(), output_dir())
    done = summary["sent"] + summary["simulated"]
    level = "success" if summary["failed"] == 0 else "error"
    flash(f"Delivered {done} certificate(s); {summary['failed']} failed and are on the resend list.", level)
    return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id) + "#delivery")


@bp.route("/certificates/<code>/resend", methods=["POST"])
@login_required("organizer")
def resend_one(code):
    conn = get_db()
    try:
        cert = repository.get_certificate(conn, code)
    except NotFoundError:
        abort(404)
    owned_seminar(cert["seminar_id"])
    summary = certificate_service.deliver(conn, [cert], email_sender(), base_url(), output_dir())
    if summary["failed"]:
        flash(f"Still failing: {summary['errors'][0]}. Fix the email address, then resend.", "error")
    else:
        flash(f"Certificate re-sent to {cert['email']}.", "success")
    return redirect(url_for("pages.seminar_detail", seminar_id=cert["seminar_id"]) + "#delivery")


@bp.route("/seminars/<int:seminar_id>/certificates.zip")
@login_required("organizer")
def certificates_zip(seminar_id):
    seminar = owned_seminar(seminar_id)
    certs = repository.list_certificates(get_db(), seminar_id=seminar_id)
    if not certs:
        flash("No certificates to download yet.", "info")
        return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))
    data = certificate_service.build_zip(certs, base_url(), output_dir())
    name = "".join(ch if ch.isalnum() else "_" for ch in seminar["title"])[:40]
    return send_file(BytesIO(data), mimetype="application/zip", as_attachment=True,
                     download_name=f"certificates_{name}.zip")


@bp.route("/seminars/<int:seminar_id>/attendees.csv")
@login_required("organizer")
def attendees_csv(seminar_id):
    seminar = owned_seminar(seminar_id)
    attendees = repository.list_attendees(get_db(), seminar_id)
    # utf-8-sig adds a BOM so Excel shows names like "Peña" correctly.
    data = attendee_export.build_attendees_csv(attendees).encode("utf-8-sig")
    filename = attendee_export.export_filename(seminar["title"])
    return Response(data, mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@bp.route("/certificates/<code>.pdf")
@login_required()
def certificate_pdf(code):
    try:
        cert = repository.get_certificate(get_db(), code)
    except NotFoundError:
        abort(404)
    if not can_view_certificate(cert):
        abort(403)
    pdf = certificate_service.get_pdf(cert, base_url(), output_dir())
    return send_file(BytesIO(pdf), mimetype="application/pdf", download_name=f"{code}.pdf",
                     as_attachment=request.args.get("download") == "1")


# ------------------------------------------------- participant: join & pay

@bp.route("/seminars/<int:seminar_id>/join", methods=["POST"])
@login_required("participant")
def join(seminar_id):
    data = {"full_name": g.user.full_name, "email": g.user.email,
            "affiliation": g.user.organization, "attended_minutes": "0"}
    try:
        repository.add_attendee(get_db(), seminar_id, data, registered_via="online")
    except NotFoundError:
        abort(404)
    except SertipikoError as exc:
        flash(exc.message, "error")
    else:
        flash("You are registered. Your certificate appears here after the organizer records attendance.",
              "success")
    return redirect(url_for("pages.seminar_detail", seminar_id=seminar_id))


@bp.route("/registrations/<int:attendee_id>/pay", methods=["POST"])
@login_required("participant")
def pay(attendee_id):
    conn = get_db()
    try:
        attendee = repository.get_attendee(conn, attendee_id)
        seminar = repository.get_seminar(conn, attendee["seminar_id"])
    except NotFoundError:
        abort(404)
    if attendee["email"] != g.user.email:
        abort(403)
    if attendee["payment_status"] != "unpaid":
        flash("This registration has nothing to pay.", "info")
        return redirect(url_for("pages.dashboard"))
    gateway = payment_gateway()
    external_id = f"SRT-{attendee_id}-{secrets.token_hex(4)}"
    try:
        invoice = gateway.create_checkout(
            external_id, seminar["fee"], f"Seminar fee: {seminar['title']} (SANDBOX)", g.user.email,
            g.user.full_name,
            redirect_url=f"{base_url()}{url_for('pages.payment_return', external_id=external_id)}",
        )
    except PaymentServiceError as exc:
        flash(exc.message, "error")
        return redirect(url_for("pages.dashboard"))
    repository.create_payment(conn, attendee_id, seminar["fee"], gateway.provider, external_id,
                              invoice["invoice_id"], invoice["invoice_url"])
    return redirect(invoice["invoice_url"])


@bp.route("/payments/return")
@login_required("participant")
def payment_return():
    conn = get_db()
    external_id = request.args.get("external_id", "")
    try:
        payment = repository.get_payment(conn, external_id)
    except NotFoundError:
        abort(404)
    attendee = repository.get_attendee(conn, payment["attendee_id"])
    if attendee["email"] != g.user.email:
        abort(403)
    if payment["status"] == "pending":
        # Never trust the redirect: ask HitPay what really happened.
        try:
            invoice = payment_gateway().get_status(payment["invoice_id"])
        except PaymentServiceError as exc:
            flash(f"{exc.message} We will update it when HitPay notifies us.", "info")
            return redirect(url_for("pages.dashboard"))
        payment = apply_provider_status(conn, external_id, invoice)
    if payment["status"] == "paid":
        flash(f"Payment confirmed by HitPay (sandbox). Reference {payment['reference']}.", "success")
    else:
        flash(f"Payment not completed yet (status: {payment['status']}).", "info")
    return redirect(url_for("pages.dashboard"))
