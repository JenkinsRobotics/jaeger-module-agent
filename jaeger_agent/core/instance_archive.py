"""Versioned instance archives. Pack libraries and model installations stay external."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import tempfile
import time
import zipfile

MAX_BYTES = 1024 * 1024 * 1024
MAX_FILES = 50000
EXCLUDED = {".git", ".venv", "__pycache__", "node_modules", "cache", "caches", "models", "backups"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def included(path, credentials):
    return not (
        set(path.parts) & EXCLUDED
        or path.name.endswith(("-wal", "-shm", "-journal", ".lock"))
        or (
            not credentials
            and (set(path.parts) & {"credentials", "secrets"} or path.name.startswith(".env"))
        )
    )


def create(root: Path, destination: Path, *, credentials=False):
    root = root.resolve()
    if destination.resolve().is_relative_to(root):
        raise ValueError("Archive must be stored outside its source instance")
    records, total = {}, 0
    manifest = {
        "schema": "jaeger-instance/v1",
        "created": time.time(),
        "credentials": credentials,
        "external": "Model weights and avatar libraries outside the instance are referenced, not copied.",
        "files": records,
    }
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    try:
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for directory, dirs, files in os.walk(root, followlinks=False):
                parent = Path(directory)
                dirs[:] = [
                    d
                    for d in dirs
                    if not (parent / d).is_symlink()
                    and included((parent / d).relative_to(root), credentials)
                ]
                for name in sorted(files):
                    source = parent / name
                    relative = source.relative_to(root)
                    if (
                        source.is_symlink()
                        or not source.is_file()
                        or not included(relative, credentials)
                    ):
                        continue
                    if source.stat().st_size > MAX_BYTES - total or len(records) >= MAX_FILES:
                        raise ValueError("Instance exceeds the 1 GB / 50,000 file archive limit")
                    with source.open("rb") as stream:
                        database = stream.read(16) == b"SQLite format 3\x00"
                    if database:
                        with tempfile.TemporaryDirectory() as tmp:
                            snapshot = Path(tmp) / "snapshot.sqlite3"
                            original = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
                            copy = sqlite3.connect(snapshot)
                            try:
                                original.backup(copy)
                            finally:
                                copy.close()
                                original.close()
                            content = snapshot.read_bytes()
                    else:
                        content = source.read_bytes()
                    total += len(content)
                    if total > MAX_BYTES:
                        raise ValueError("Instance exceeds the archive limit")
                    key = relative.as_posix()
                    records[key] = {"bytes": len(content), "sha256": digest(content)}
                    archive.writestr("instance/" + key, content)
            archive.writestr("manifest.json", json.dumps(manifest))
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return manifest


def inspect(path: Path, *, require_settings=True):
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES + 1 or sum(i.file_size for i in infos) > MAX_BYTES + 10_000_000:
            raise ValueError("Archive exceeds the size or file limit")
        names = [i.filename for i in infos]
        if len(set(names)) != len(names) or "manifest.json" not in names:
            raise ValueError("Archive has duplicate entries or no manifest")
        if archive.getinfo("manifest.json").file_size > 10_000_000:
            raise ValueError("Manifest is too large")
        manifest = json.loads(archive.read("manifest.json"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != "jaeger-instance/v1"
            or not isinstance(manifest.get("files"), dict)
            or type(manifest.get("credentials")) is not bool
        ):
            raise ValueError("Not a Jaeger Agent instance archive")
        expected = {"manifest.json"} | {"instance/" + name for name in manifest["files"]}
        if set(names) != expected:
            raise ValueError("Archive contents do not match the manifest")
        for info in infos:
            relative = PurePosixPath(info.filename)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or "\\" in info.filename
                or "\x00" in info.filename
                or relative.as_posix() != info.filename
                or stat.S_IFMT(info.external_attr >> 16) not in {0, stat.S_IFREG}
            ):
                raise ValueError("Archive contains an unsafe path or non-file entry")
            if info.filename == "manifest.json":
                continue
            record = manifest["files"][info.filename.removeprefix("instance/")]
            data = archive.read(info)
            if (
                not isinstance(record, dict)
                or len(data) != record.get("bytes")
                or digest(data) != record.get("sha256")
            ):
                raise ValueError("Archive checksum failed")
        if require_settings and "operator.json" not in manifest["files"]:
            raise ValueError("Archive is missing operator settings")
        return manifest


def extract(path: Path, target: Path, *, require_settings=True):
    manifest = inspect(path, require_settings=require_settings)
    if target.exists():
        raise ValueError("Restore destination already exists")
    target.mkdir(mode=0o700, parents=True)
    with zipfile.ZipFile(path) as archive:
        for name in manifest["files"]:
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(archive.read("instance/" + name))
    return manifest
