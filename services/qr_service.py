"""goQR (api.qrserver.com) client: a QR code that opens the verification page.

Free and keyless. Each QR image is cached on disk and in memory because a
code's QR never changes, which keeps us well inside the free usage limits.
"""
import hashlib
from pathlib import Path

import requests

from config import BASE_DIR
from errors import QRServiceError

GOQR_URL = "https://api.qrserver.com/v1/create-qr-code/"
TIMEOUT_SECONDS = 5
CACHE_DIR = BASE_DIR / "data" / "cache" / "qr"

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
        )
        response.raise_for_status()
    except requests.RequestException as exc:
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
