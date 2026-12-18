"""Draws one certificate as a PDF page with fpdf2."""
from io import BytesIO

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from errors import QRServiceError, ValidationError
from services import qr_service
from services.signature_image import signature_bytes
from services.template_renderer import render

PAGE_W, PAGE_H = 297, 210  # A4 landscape in millimetres
NAME_MAX_WIDTH = 230
NAME_MAX_SIZE = 40
NAME_MIN_SIZE = 18

# Characters the built-in PDF fonts cannot draw, with safe replacements.
REPLACEMENTS = {"—": "-", "–": "-", "‘": "'", "’": "'",
                "“": '"', "”": '"', "…": "..."}


def pdf_safe(text: str) -> str:
    for bad, good in REPLACEMENTS.items():
        text = text.replace(bad, good)
    return text.encode("latin-1", "replace").decode("latin-1")


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """'#1f4e79' -> (31, 78, 121)."""
    value = color.strip().lstrip("#")
    if len(value) != 6:
        raise ValidationError("Accent color must look like #1f4e79.", "accent_color")
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError as exc:
        raise ValidationError("Accent color must look like #1f4e79.", "accent_color") from exc


def fit_font_size(pdf: FPDF, text: str, max_width: float, size: int, min_size: int) -> int:
    """Largest font size (stepping down by 2) at which `text` fits `max_width`.

    Recursion: base case is "it fits" or "we reached the smallest size";
    otherwise try again two points smaller. Long names such as
    "Ma. Cristina Dela Cruz-Villanueva" shrink instead of overflowing.
    """
    pdf.set_font("Times", "B", size)
    if pdf.get_string_width(text) <= max_width or size <= min_size:
        return size
    return fit_font_size(pdf, text, max_width, size - 2, min_size)


def render_certificate(data: dict, fetch_qr=None) -> bytes:
    """Return the PDF bytes for one certificate.

    `data` keys: name, seminar, date, venue, speaker, hours, code, organizer,
    heading, body, signatory_name, signatory_title, accent_color, verify_url.
    """
    fetch_qr = fetch_qr or qr_service.get_qr_png  # looked up at call time so tests can patch it
    accent = hex_to_rgb(data.get("accent_color") or "#1f4e79")
    body_text = pdf_safe(render(data["body"], data))
    name = pdf_safe(data["name"])

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(False)
    pdf.set_title(f"Certificate {data['code']}")
    pdf.set_author(pdf_safe(data.get("organizer", "")))
    pdf.add_page()

    # Double border in the accent color
    pdf.set_draw_color(*accent)
    pdf.set_line_width(1.6)
    pdf.rect(8, 8, PAGE_W - 16, PAGE_H - 16)
    pdf.set_line_width(0.4)
    pdf.rect(12, 12, PAGE_W - 24, PAGE_H - 24)

    # Organizer line and heading
    pdf.set_text_color(90, 90, 90)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(20, 24)
    pdf.cell(PAGE_W - 40, 8, pdf_safe(data.get("organizer", "")).upper(), align="C")

    pdf.set_text_color(*accent)
    pdf.set_font("Times", "B", 30)
    pdf.set_xy(20, 36)
    pdf.cell(PAGE_W - 40, 14, pdf_safe(data["heading"]), align="C")

    pdf.set_text_color(60, 60, 60)
    pdf.set_font("Helvetica", "", 12)
    pdf.set_xy(20, 58)
    pdf.cell(PAGE_W - 40, 8, "is awarded to", align="C")

    # Attendee name, shrunk to fit
    size = fit_font_size(pdf, name, NAME_MAX_WIDTH, NAME_MAX_SIZE, NAME_MIN_SIZE)
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Times", "B", size)
    pdf.set_xy(20, 70)
    pdf.cell(PAGE_W - 40, 18, name, align="C")
    pdf.set_draw_color(*accent)
    pdf.line(60, 90, PAGE_W - 60, 90)

    # Body text from the template
    pdf.set_font("Helvetica", "", 13)
    pdf.set_text_color(50, 50, 50)
    pdf.set_xy(40, 98)
    pdf.multi_cell(PAGE_W - 80, 7, body_text, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Signature image (uploaded by the organizer), sitting on the signatory line
    signature = signature_bytes(data.get("signature_png"))
    if signature:
        pdf.image(BytesIO(signature), x=50, y=143, w=60, h=18, keep_aspect_ratio=True)

    # Signatory
    if data.get("signatory_name"):
        pdf.set_draw_color(80, 80, 80)
        pdf.line(40, 162, 120, 162)
        pdf.set_xy(40, 163)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(80, 6, pdf_safe(data["signatory_name"]), align="C")
        pdf.set_xy(40, 169)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(80, 5, pdf_safe(data.get("signatory_title", "")), align="C")

    # QR code (goQR) with a text fallback when the service is down
    qr_x, qr_y, qr_size = PAGE_W - 62, 130, 36
    try:
        try:
            png = fetch_qr(data["verify_url"])          # goQR external API
        except QRServiceError:
            png = qr_service.local_qr_png(data["verify_url"])  # offline fallback
        pdf.image(BytesIO(png), x=qr_x, y=qr_y, w=qr_size, h=qr_size)
    except QRServiceError:
        pdf.set_draw_color(160, 160, 160)
        pdf.rect(qr_x, qr_y, qr_size, qr_size)
        pdf.set_xy(qr_x, qr_y + 12)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(qr_size, 4, "QR unavailable.\nVerify with the code below.", align="C")

    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(*accent)
    pdf.set_xy(qr_x - 22, qr_y + qr_size + 2)
    pdf.cell(qr_size + 44, 5, data["code"], align="C")
    pdf.set_font("Helvetica", "", 7)
    pdf.set_text_color(100, 100, 100)
    pdf.set_xy(qr_x - 22, qr_y + qr_size + 7)
    pdf.cell(qr_size + 44, 4, pdf_safe(data["verify_url"]), align="C")

    return bytes(pdf.output())
