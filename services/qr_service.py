"""goQR (api.qrserver.com) client: a QR code that opens the verification page.

Free and keyless. Each QR image is cached on disk and in memory because a
code's QR never changes, which keeps us well inside the free usage limits.
If goQR is down or blocks the server, local_qr_png() draws the same QR code
offline with the segno library, so certificates always carry a scannable QR.
"""
import hashlib
import io
import logging
from pathlib import Path

import requests
import segno

from config import BASE_DIR
from errors import QRServiceError

GOQR_URL = "https://api.qrserver.com/v1/create-qr-code/"
TIMEOUT_SECONDS = 5
CACHE_DIR = BASE_DIR / "data" / "cache" / "qr"
HEADERS = {"User-Agent": "Sertipiko/1.0 (ELEC4 case study certificate generator)"}
log = logging.getLogger(__name__)

_memory_cache: dict[str, bytes] = {}


def _cache_path(data: str, size: int, cache_dir: Path) -> Path:
    digest = hashlib.sha1(f"{size}:{data}".encode("utf-8")).hexdigest()
    return cache_dir / f"{digest}.png"


def get_qr_png(data: str, size: int = 200, cache_dir: Path = CACHE_DIR) -> bytes:
    """Return PNG bytes for a QR code of `data`. Raises QRServiceError on failure."""
    if not data:
        raise QRServiceError("Nothing to encode in the QR code.")

    key = f"{size}:{data}"
    if key in _memory_cache:
        return _memory_cache[key]

    path = _cache_path(data, size, cache_dir)
    if path.exists():
        png = path.read_bytes()
        _memory_cache[key] = png
        return png

    try:
        response = requests.get(
            GOQR_URL,
            params={"data": data, "size": f"{size}x{size}", "format": "png", "margin": 4},
            timeout=TIMEOUT_SECONDS,
            headers=HEADERS,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        log.warning("goQR request failed: %r", exc)
        raise QRServiceError("QR code service (goQR) is unavailable right now.") from exc
    else:
        content_type = response.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            raise QRServiceError("QR code service returned something that is not an image.")
        png = response.content
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        except OSError:
            pass  # cache is optional; the certificate still gets its QR
        _memory_cache[key] = png
        return png


def clear_memory_cache() -> None:
    _memory_cache.clear()


def local_qr_png(data: str, size: int = 200) -> bytes:
    """Offline fallback: draw the QR code on our own server with segno."""
    if not data:
        raise QRServiceError("Nothing to encode in the QR code.")
    qr = segno.make(data, error="m")
    buffer = io.BytesIO()
    scale = max(1, size // qr.symbol_size(border=4)[0])
    qr.save(buffer, kind="png", scale=scale, border=4)
    return buffer.getvalue()
