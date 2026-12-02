"""Certificate PDFs on demand, ZIP batches and email delivery with a log."""
import io
import zipfile
from html import escape
from pathlib import Path

from errors import EmailServiceError
from pipeline.generate import certificate_path
from services import repository
from services.email_service import EmailMessage, EmailSender
from services.pdf_renderer import render_certificate


def get_pdf(cert: dict, base_url: str, output_dir: str) -> bytes:
    """Return the saved PDF, rendering it first if it is not on disk yet.

    Free hosting plans wipe the disk on restart, so PDFs are rebuilt when
    missing instead of being treated as lost.
    """
    path = certificate_path(output_dir, cert["seminar_id"], cert["code"])
    if path.exists():
        return path.read_bytes()
    pdf_bytes = render_certificate(repository.certificate_render_data(cert, base_url))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pdf_bytes)
    except OSError:
        pass
    return pdf_bytes


def build_zip(certs: list[dict], base_url: str, output_dir: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for cert in certs:
            safe_name = "".join(ch if ch.isalnum() else "_" for ch in cert["full_name"]).strip("_")
            archive.writestr(f"{safe_name}_{cert['code']}.pdf", get_pdf(cert, base_url, output_dir))
    return buffer.getvalue()


def compose_email(cert: dict, base_url: str) -> tuple[str, str]:
    verify_url = f"{base_url.rstrip('/')}/verify/{cert['code']}"
    subject = f"Your certificate: {cert['title']}"
    html = (
        f"<p>Hi {escape(cert['full_name'].split()[0])},</p>"
        f"<p>Thank you for attending <strong>{escape(cert['title'])}</strong>. "
        f"Your certificate is attached as a PDF.</p>"
        f"<p>Certificate code: <strong>{escape(cert['code'])}</strong><br>"
        f"Anyone can check it at <a href=\"{escape(verify_url)}\">{escape(verify_url)}</a>.</p>"
        f"<p>{escape(cert['organizer_org'] or cert['organizer_name'])}</p>"
    )
    return subject, html


def deliver(conn, certs: list[dict], sender: EmailSender, base_url: str, output_dir: str,
            attach: bool = True) -> dict:
    """Email each certificate and log every attempt. One failure never stops the batch."""
    summary = {"sent": 0, "simulated": 0, "failed": 0, "errors": []}
    for cert in certs:
        subject, html = compose_email(cert, base_url)
        pdf = get_pdf(cert, base_url, output_dir) if attach else b""
        message = EmailMessage(cert["email"], cert["full_name"], subject, html,
                               f"Certificate_{cert['code']}.pdf", pdf)
        try:
            result = sender.send(message)
        except EmailServiceError as exc:
            repository.record_delivery(conn, cert["id"], cert["email"], "failed", sender.provider, exc.message)
            summary["failed"] += 1
            summary["errors"].append(f"{cert['email']}: {exc.message}")
        else:
            repository.record_delivery(conn, cert["id"], cert["email"], result.status, result.provider, result.message)
            summary[result.status] += 1
    return summary


def invalidate_pdfs(output_dir: str, seminar_id: int) -> None:
    """Delete a seminar's saved PDFs after its template, details or attendees change.

    They are rebuilt on the next download or email, so nobody receives a
    certificate with an old name or wording.
    """
    folder: Path = certificate_path(output_dir, seminar_id, "x").parent
    if folder.exists():
        for pdf in folder.glob("*.pdf"):
            pdf.unlink(missing_ok=True)
