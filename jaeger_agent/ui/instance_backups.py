"""Archive lifecycle and restart-time restoration of a stopped instance."""

import json
import os
import re
import shutil
import uuid

from ..core import instance_archive as archive
from . import settings


def directory(root):
    path = root.parent / (root.name + "-backups")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def file(root, identifier, suffix=".zip"):
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError("Invalid backup ID")
    return directory(root) / (identifier + suffix)


def pending(root):
    return directory(root) / "restore.json"


def snapshot(app, credentials=False):
    with app.lock:
        app._idle()
        # Persist even a fresh instance before its first backup.
        settings.save(app.settings_path, app.settings)
        identifier = uuid.uuid4().hex
        manifest = archive.create(app.root, file(app.root, identifier), credentials=credentials)
        return {"id": identifier, "manifest": manifest}


def stage(app, identifier):
    with app.lock:
        app._idle()
        path = file(app.root, identifier)
        manifest = archive.inspect(path)
        import zipfile

        with zipfile.ZipFile(path) as z:
            settings.Settings.model_validate_json(z.read("instance/operator.json"))
        marker = pending(app.root)
        temporary = marker.with_suffix(".tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump({"id": identifier}, stream)
        temporary.replace(marker)
        return {"ok": True, "files": len(manifest["files"]), "restart_required": True}


def restore_on_start(root):
    """Called before opening databases. Preserve the previous root for recovery."""
    marker = pending(root)
    if not marker.exists():
        return None
    identifier = json.loads(marker.read_text())["id"]
    source = file(root, identifier)
    target = root.parent / ("." + root.name + "-restore-" + uuid.uuid4().hex)
    previous = root.parent / (root.name + "-before-restore-" + uuid.uuid4().hex)
    try:
        manifest = archive.extract(source, target)
        restored = settings.load(target / "operator.json")
        restored.automation.enabled = False
        restored.agent.helper_auto_followup = False
        restored.deepthink.enabled = False
        for connection in restored.integrations:
            connection.receive_messages = False
        settings.save(target / "operator.json", restored)
        if not manifest["credentials"] and (root / "credentials").is_dir():
            shutil.copytree(root / "credentials", target / "credentials", symlinks=True)
        # Preexisting roots are moved, never overwritten or deleted.
        if root.exists():
            root.rename(previous)
        try:
            target.rename(root)
        except BaseException:
            if previous.exists():
                previous.rename(root)
            raise
        marker.unlink()
        return str(previous)
    finally:
        if target.exists():
            shutil.rmtree(target)
