"""Deliverable verification: did the files a task promised actually land?

The verify gate checks claims in text and Deep Think checks the tool trace.
Neither opens the result. This module checks a small data-only contract
against the files on disk:

    {"artifacts": ["notes/report.json"],
     "checks": [{"path": "notes/report.json", "pointer": "/status", "equals": "ok"}]}

Each artifact must be a nonempty regular file of at most 16 MiB inside the
given folder, reached without following any symlink. A check compares the
JSON value at an RFC 6901 pointer. The receipt carries each file's size and
SHA-256. A contract never holds a command: nothing here executes anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_MAX_FILE_SIZE = 16 * 1024 * 1024

_BLOCKED_NAMES = {
    "secrets.json", "secrets.env", "credentials.json", "identity.json",
    "entity_identity.json", "owner_profile.json", "remote_hosts.json",
    "mcp_servers.json", "permission_rules.json", "id_rsa", "id_ed25519",
}
_BLOCKED_SUFFIXES = (
    ".db", ".sqlite", ".sqlite3", ".wal", ".shm",
    ".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm",
    ".pem", ".key", ".p12", ".pfx",
)


class _ContentMismatch(ValueError):
    pass


def normalize_contract(value: Any) -> dict[str, Any]:
    """Validate a contract and return its clean form. Raises ``ValueError``."""
    if not isinstance(value, Mapping) or "artifacts" not in value or set(value) - {"artifacts", "checks"}:
        raise ValueError("Provide an artifacts list and optional data checks.")
    paths = value["artifacts"]
    if not isinstance(paths, list) or not 1 <= len(paths) <= 4:
        raise ValueError("Declare between one and four expected files.")
    clean = []
    for path in paths:
        if not isinstance(path, str) or not 1 <= len(path) <= 240 or "\\" in path or "\x00" in path:
            raise ValueError("Artifact paths must be relative file paths.")
        parts = path.split("/")
        if any(not part or part.startswith(".") or part.casefold() in _BLOCKED_NAMES for part in parts):
            raise ValueError("Artifact paths cannot leave the folder or point to hidden or credential files.")
        if parts[-1].casefold().endswith(_BLOCKED_SUFFIXES):
            raise ValueError("Credential and database files are not deliverable files.")
        clean.append(path)
    if len({p.casefold() for p in clean}) != len(clean):
        raise ValueError("Artifact paths must be unique.")
    result: dict[str, Any] = {"artifacts": clean}
    checks = value.get("checks", [])
    if not isinstance(checks, list) or len(checks) > 12:
        raise ValueError("Provide at most twelve data checks.")
    normalized = []
    for check in checks:
        if not isinstance(check, Mapping) or set(check) != {"path", "pointer", "equals"}:
            raise ValueError("A JSON check needs path, pointer, and equals.")
        path, pointer = check["path"], check["pointer"]
        if not isinstance(path, str) or path not in clean:
            raise ValueError("A data check must target a declared artifact.")
        if not isinstance(pointer, str) or len(pointer) > 240 or (pointer and not pointer.startswith("/")):
            raise ValueError("Use an RFC 6901 JSON pointer, or an empty pointer for the whole document.")
        if any("~" in part.replace("~0", "").replace("~1", "") for part in pointer.split("/")):
            raise ValueError("An invalid escape appears in the JSON pointer.")
        try:
            encoded = json.dumps(check["equals"], allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("The expected value must be JSON data.") from exc
        if len(encoded) > 8192:
            raise ValueError("An expected value must be at most 8 KiB of JSON.")
        normalized.append({"path": path, "pointer": pointer, "equals": json.loads(encoded)})
    if normalized:
        result["checks"] = normalized
    return result


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _bad_constant(_value):
    raise ValueError("non-finite JSON constant")


def _json_at(value, pointer):
    for part in pointer.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]{0,8}", key):
            value = value[int(key)]
        elif isinstance(value, dict):
            value = value[key]
        else:
            raise KeyError(key)
    return value


def _same_json(left, right):
    """Equality that keeps ``True`` apart from ``1`` but lets ``1`` equal ``1.0``."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_json(left[k], v) for k, v in right.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_json(a, b) for a, b in zip(left, right))
    return left == right


def _verify_open_stream(stream, name, checks):
    before = os.fstat(stream.fileno())
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _MAX_FILE_SIZE:
        raise ValueError("expected a nonempty regular file at most 16 MiB")
    digest = hashlib.sha256()
    content = bytearray() if checks else None
    size = 0
    while block := stream.read(65536):
        size += len(block)
        if size > _MAX_FILE_SIZE:
            raise ValueError("file exceeded size limit during verification")
        digest.update(block)
        if content is not None:
            content.extend(block)
    after = os.fstat(stream.fileno())
    if size != before.st_size or (before.st_mtime_ns, before.st_ctime_ns, before.st_size) != (
        after.st_mtime_ns, after.st_ctime_ns, after.st_size
    ):
        raise ValueError("file changed during verification")
    receipt = {"path": name, "size_bytes": size, "sha256": digest.hexdigest()}
    if content is not None:
        try:
            data = json.loads(content, object_pairs_hook=_unique_object, parse_constant=_bad_constant)
            for check in checks:
                pointer = check["pointer"]
                if not _same_json(_json_at(data, pointer), check["equals"]):
                    raise _ContentMismatch(
                        f"JSON value does not match the check at {pointer or '/ (document)'!r}: {name}")
        except _ContentMismatch:
            raise
        except (ValueError, KeyError, IndexError, RecursionError) as exc:
            raise _ContentMismatch(f"The JSON check could not be evaluated: {name}") from exc
        receipt["verified_checks"] = [{"kind": "json_equals", "pointer": c["pointer"]} for c in checks]
    return receipt


def _check_file(folder, name, checks):
    """Open ``name`` under ``folder`` following no symlink, intermediate
    directories included, and never opening a device for reading."""
    # ponytail: POSIX only. Without dir_fd/O_NOFOLLOW (Windows) this fails
    # closed as "missing or unreadable"; add an lstat-walk fallback if the
    # Agent ever runs Deep Think there.
    if not (hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")
            and os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd):
        raise ValueError("symlink-safe open is unavailable on this platform")
    folder_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(folder, folder_flags)
    parts = name.split("/")
    try:
        for directory in parts[:-1]:
            child = os.open(directory, folder_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        if not stat.S_ISREG(os.stat(parts[-1], dir_fd=parent, follow_symlinks=False).st_mode):
            raise ValueError("not a regular file")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            return _verify_open_stream(stream, name, checks)
    finally:
        os.close(parent)


def verify_deliverables(folder: Any, contract: Any) -> dict[str, Any]:
    """Check ``contract`` against the files under ``folder``.

    Returns ``{"status": "verified", "artifacts": [receipt, ...]}`` or
    ``{"status": "failed", "error": reason}``. Never raises."""
    try:
        spec = normalize_contract(contract)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    verified = []
    for name in spec["artifacts"]:
        checks = [c for c in spec.get("checks", []) if c["path"] == name]
        try:
            verified.append(_check_file(Path(folder).resolve(), name, checks))
        except _ContentMismatch as exc:
            return {"status": "failed", "error": str(exc)}
        except (OSError, ValueError):
            return {"status": "failed", "error": f"Expected file is missing, unreadable, or invalid: {name}"}
    return {"status": "verified", "artifacts": verified}


__all__ = ["normalize_contract", "verify_deliverables"]
