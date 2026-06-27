"""
web/image_cache.py — Local image file cache utilities.

Responsibilities:
  - url_to_filename: derive deterministic filename from CDN URL + MIME type
  - parse_data_url:  split "data:mime;base64,..." into (mime, bytes)
  - save_image_file: write image bytes to IMAGES_DIR idempotently
"""

import base64
import hashlib
from pathlib import Path

IMAGES_DIR: Path = Path.home() / ".xhs" / "images"

_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg":  ".jpg",
    "image/webp": ".webp",
    "image/png":  ".png",
    "image/gif":  ".gif",
}


def url_to_filename(url: str, mime_type: str) -> str:
    """Return a deterministic local filename for a CDN image URL.

    Format: <md5(url)[:16]><ext>
    Unknown MIME types default to .jpg.
    """
    ext = _MIME_TO_EXT.get(mime_type.lower(), ".jpg")
    hash_prefix = hashlib.md5(url.encode()).hexdigest()[:16]
    return f"{hash_prefix}{ext}"


def parse_data_url(data_url: str) -> tuple[str, bytes]:
    """Split 'data:image/jpeg;base64,XXXXX' into (mime_type, raw_bytes)."""
    header, b64 = data_url.split(",", 1)
    mime_type = header.split(":")[1].split(";")[0]
    return mime_type, base64.b64decode(b64)


def save_image_file(filename: str, data_bytes: bytes) -> bool:
    """Write data_bytes to IMAGES_DIR/<filename>.

    Returns True if newly written, False if file already exists (skipped).
    """
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    target = IMAGES_DIR / filename
    if target.exists():
        return False
    target.write_bytes(data_bytes)
    return True
