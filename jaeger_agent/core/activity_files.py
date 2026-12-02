"""Bounded before/after evidence for the built-in sandboxed file tools only.

No filesystem watcher and no inference about shell side effects. Recheck the
existing write AND read boundaries before each snapshot; never read secrets.
"""
from difflib import unified_diff
from itertools import islice
import os
import stat

LIMIT = 64_000
WRITES = {"write_file", "file_write", "append_file", "patch", "edit_file", "delete_file"}


def targets(name, args):
    if name in WRITES:
        return [args.get("path")]
    if name == "move_file":
        return [args.get("src"), args.get("dst")]
    if name == "copy_file":
        return [args.get("dst")]
    return []


def snapshot(path):
    from .workspace import _resolve_write, _resolve_read
    try:
        target = _resolve_read(str(_resolve_write(path)))
        try:
            fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | os.O_NONBLOCK)
        except FileNotFoundError:
            return {"exists": False, "text": ""}
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
                return {"exists": True, "reason": "Diff unavailable for a large or non-text file."}
            raw = source.read(LIMIT + 1)
        if len(raw) > LIMIT or b"\0" in raw:
            return {"exists": True, "reason": "Diff unavailable for a large or binary file."}
        return {"exists": True, "text": raw.decode("utf-8")}
    except Exception:
        return {"reason": "File contents were not available for preview."}


def begin(name, args):
    return {path: snapshot(path) for path in targets(name, args) if isinstance(path, str) and path}


def finish(before):
    changes = []
    for path, old in before.items():
        new = snapshot(path)
        kind = "created" if old.get("exists") is False and new.get("exists") else (
            "deleted" if old.get("exists") and new.get("exists") is False else "edited")
        if "text" not in old or "text" not in new:
            changes.append({"path": path, "kind": "unavailable", "note": old.get("reason") or new.get("reason")})
            continue
        if old == new:
            continue
        lines = list(islice(unified_diff(old["text"].splitlines(), new["text"].splitlines(),
            fromfile=path, tofile=path, lineterm="", n=3), 401))
        shown, size = [], 0
        for line in lines[:400]:
            if size + len(line) + 1 > 16000:
                break
            shown.append(line)
            size += len(line) + 1
        changes.append({"path": path, "kind": kind, "diff": "\n".join(shown),
                        "truncated": len(shown) < len(lines),
                        "added": sum(s.startswith("+") for s in shown[2:]),
                        "removed": sum(s.startswith("-") for s in shown[2:])})
    return changes
