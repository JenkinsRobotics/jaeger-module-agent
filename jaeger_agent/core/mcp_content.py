"""Turn an MCP tool reply's content blocks into the text the model reads.

Text blocks pass through. An image block is decoded and saved under the
instance's ``skills/mcp_images/`` so the existing ``vision_analyze`` tool
(which reads images from ``skills/``) can look at it; the model gets the
path, never the base64. Anything else stays "[non-text content]".
"""

from __future__ import annotations

import base64
import hashlib
import re

MAX_IMAGE_BYTES = 10 * 1024 * 1024
# Only formats vision_analyze (Pillow) can open.
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
        "image/webp": "webp", "image/gif": "gif"}
_PLACEHOLDER = "[non-text content]"


def _image_of(item) -> tuple[str, str] | None:
    """``(mime, base64)`` for an image block or an embedded image resource."""
    resource = getattr(item, "resource", None)
    for holder, field in ((item, "data"), (resource, "blob")):
        mime = str(getattr(holder, "mimeType", "") or "").lower()
        data = getattr(holder, field, None)
        if mime in _EXT and isinstance(data, str) and data.strip():
            return mime, data.strip()
    return None


def _save_image(mime: str, data: str, server: str) -> str:
    if len(data) * 3 // 4 > MAX_IMAGE_BYTES:
        return f"[image too large to keep: {mime}]"
    try:
        raw = base64.b64decode(data)
    except ValueError:
        return _PLACEHOLDER
    note = f"{mime}, {len(raw)} bytes"
    try:
        from .workspace import get_layout

        folder = get_layout().skills_dir / "mcp_images"
        folder.mkdir(parents=True, exist_ok=True)
        prefix = re.sub(r"[^a-zA-Z0-9_-]+", "_", server or "mcp")[:24]
        # Named by content, so the same image is stored once.
        # ponytail: nothing prunes this folder; add a cap if it grows.
        name = f"{prefix}_{hashlib.sha256(raw).hexdigest()[:16]}.{_EXT[mime]}"
        (folder / name).write_bytes(raw)
    except (OSError, RuntimeError):  # no workspace bound, or disk refused
        return f"[image received, not saved: {note}]"
    return (f"[image saved: mcp_images/{name} ({note}); "
            "vision_analyze can look at this path]")


def render_content(items, *, server: str = "") -> str:
    parts = []
    for item in items or ():
        text = getattr(item, "text", None)
        if isinstance(text, str):
            parts.append(text)
            continue
        image = _image_of(item)
        parts.append(_save_image(*image, server) if image else _PLACEHOLDER)
    return "\n".join(parts)
