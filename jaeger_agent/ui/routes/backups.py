"""Private backup download, bounded uploads, validation and staged restore."""

import base64
import json
import uuid

from .. import instance_backups as backups
from ...core import instance_archive as archive
from ..replies import File


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or not path.startswith("/api/backups"):
        return None
    if method == "GET" and path == "/api/backups":
        rows = []
        for file in sorted(
            backups.directory(app.root).glob("*.zip"), key=lambda f: f.stat().st_mtime, reverse=True
        ):
            rows.append(
                {"id": file.stem, "bytes": file.stat().st_size, "created": file.stat().st_mtime}
            )
        return 200, {
            "backups": rows,
            "pending": json.loads(backups.pending(app.root).read_text())
            if backups.pending(app.root).exists()
            else None,
        }
    if method == "GET" and path == "/api/backups/download":
        return 200, File(backups.file(app.root, body.get("?", {}).get("id")), "application/zip")
    if method != "POST":
        return None
    with app.lock:
        if path == "/api/backups/create":
            if type(body.get("credentials", False)) is not bool:
                raise ValueError("Credentials option must be true or false")
            return 200, backups.snapshot(app, body.get("credentials", False))
        if path == "/api/backups/inspect":
            return 200, archive.inspect(backups.file(app.root, body.get("id")))
        if path == "/api/backups/restore":
            return 200, backups.stage(app, body.get("id"))
        if path == "/api/backups/cancel-restore":
            backups.pending(app.root).unlink(missing_ok=True)
            return 200, {"ok": True}
        if path == "/api/backups/upload":
            identifier = body.get("id") or uuid.uuid4().hex
            file = backups.file(app.root, identifier, ".upload")
            if backups.file(app.root, identifier).exists():
                raise ValueError("A completed backup already has this ID")
            offset = body.get("offset")
            if type(offset) is not int or offset != (file.stat().st_size if file.exists() else 0):
                raise ValueError("Upload offset changed; start again")
            chunk = base64.b64decode(body.get("data", ""), validate=True)
            if len(chunk) > 128000 or offset + len(chunk) > archive.MAX_BYTES:
                raise ValueError("Upload exceeds the archive limit")
            import os

            fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as stream:
                stream.write(chunk)
            if body.get("finish") is True:
                try:
                    archive.inspect(file)
                    file.rename(backups.file(app.root, identifier))
                except Exception:
                    file.unlink(missing_ok=True)
                    raise
            return 200, {"id": identifier, "offset": offset + len(chunk)}
    return None
