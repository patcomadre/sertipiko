"""Prepares an uploaded signature image for the certificate.

The organizer uploads a scan or photo of the signatory's signature (PNG or
JPG). It is checked, the white paper behind the ink is made transparent,
it is trimmed and shrunk, and it is kept in the database as base64 PNG text,
so it survives a Render restart (the disk there is wiped).
"""
import base64
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from errors import ValidationError

MAX_UPLOAD_BYTES = 1024 * 1024          # 1 MB
ALLOWED_FORMATS = {"PNG", "JPEG"}
MAX_PIXELS = 40_000_000                 # refuse "decompression bomb" images
OUTPUT_SIZE = (600, 200)                # largest stored width and height, in pixels
PAPER_LEVEL = 200                       # pixels lighter than this count as paper


def prepare_signature(raw: bytes) -> str:
    """Check the upload and return it as base64 PNG text with a transparent background."""
    if not raw:
        raise ValidationError("Choose a signature image first.", "signature")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError("The signature image must be 1 MB or smaller.", "signature")
    try:
        image = Image.open(BytesIO(raw))
        if image.format not in ALLOWED_FORMATS:
            raise ValidationError("The signature must be a PNG or JPG image.", "signature")
        if image.width * image.height > MAX_PIXELS:
            raise ValidationError("The signature image is too large. Crop it first.", "signature")
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValidationError("That file is not a readable PNG or JPG image.", "signature") from exc

    image = ImageOps.exif_transpose(image).convert("RGBA")
    # Ink stays, paper goes: light pixels become transparent.
    gray = image.convert("L")
    ink = gray.point(lambda level: 255 if level < PAPER_LEVEL else 0)
    alpha = Image.composite(image.getchannel("A"), Image.new("L", image.size, 0), ink)
    image.putalpha(alpha)
    box = alpha.getbbox()
    if box is None:
        raise ValidationError("No signature was found in the image. Use dark ink on white paper.", "signature")
    image = image.crop(box)
    image.thumbnail(OUTPUT_SIZE)

    out = BytesIO()
    image.save(out, format="PNG", optimize=True)
    return base64.b64encode(out.getvalue()).decode("ascii")


def signature_bytes(stored: str | None) -> bytes | None:
    """The PNG bytes of a stored signature, or None when there is none."""
    if not stored:
        return None
    try:
        return base64.b64decode(stored, validate=True)
    except ValueError:
        return None
