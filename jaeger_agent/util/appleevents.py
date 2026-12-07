"""Serialised, bounded ``osascript`` calls for the Apple-app tools.

Mail, Notes and Reminders each answer AppleEvents on one main queue, so
two ``osascript`` calls at once (two threads, or the Agent and another
Jaeger process) contend and time out together. ``appleevents_lock``
holds a per-app thread lock AND an ``fcntl.flock`` lockfile, so calls
queue instead. The lockfile path matches Jaeger AI's, so the two
products serialise against each other on the same Mac.

Used by tools/reminders.py, tools/notes.py and tools/mail.py.
# ponytail: tools/calendar.py, email.py and contacts.py still call
# osascript directly — move them onto run_applescript if they start
# timing out under concurrent use.
"""

from __future__ import annotations

import contextlib
import os
import platform
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Iterator

try:
    import fcntl
except ImportError:  # non-POSIX: the thread lock still applies
    fcntl = None  # type: ignore[assignment]

FIELD_SEP = "\x1f"
ROW_SEP = "\x1e"

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_SAFE_TARGET = re.compile(r"[^a-z0-9_-]+")


def _lock_dir() -> Path:
    override = os.environ.get("JAEGER_APPLEEVENTS_LOCK_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    state_root = os.environ.get("JAEGER_STATE_DIR") or os.environ.get("JAEGER_HOME")
    if state_root:
        return Path(state_root).expanduser() / "run"
    return Path.home() / ".jaeger" / "run"


@contextlib.contextmanager
def appleevents_lock(target: str = "global") -> Iterator[None]:
    """Serialise AppleEvents to ``target`` across threads AND processes."""
    slug = _SAFE_TARGET.sub("-", (target or "global").strip().lower()).strip("-") or "global"
    lock_file = _lock_dir() / f"appleevents-{slug}.lock"
    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.setdefault(str(lock_file), threading.RLock())
    with tlock:
        fd: int | None = None
        try:
            lock_file.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            # Read-only state dir: the in-process thread lock still holds.
            if fd is not None:
                with contextlib.suppress(OSError):
                    os.close(fd)
                fd = None
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)  # closing the descriptor releases the flock


def escape_applescript(text: str) -> str:
    """Escape backslashes and double-quotes for an AppleScript string literal."""
    return (text or "").replace("\\", "\\\\").replace('"', '\\"')


def run_applescript(
    script: str,
    *,
    target: str,
    timeout_seconds: float = 25.0,
    argv: list[str] | None = None,
    language: str = "AppleScript",
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run one ``osascript`` call under the ``target`` lock. Never raises.

    Returns ``{ok, output, error}``. ``runner`` replaces
    ``subprocess.run`` (tests pass a stub; nothing else should)."""
    if platform.system() != "Darwin":
        return {"ok": False, "output": "",
                "error": f"{target} is only available on macOS (got {platform.system()})"}
    if shutil.which("osascript") is None:
        return {"ok": False, "output": "",
                "error": "osascript not on PATH (macOS-only utility)"}
    cmd = ["osascript", "-l", language, "-e", script, *(argv or [])]
    try:
        with appleevents_lock(target):
            out = (runner or subprocess.run)(
                cmd, check=False, capture_output=True, text=True,
                timeout=timeout_seconds,
            )
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "",
                "error": (f"AppleScript timed out after {timeout_seconds}s. This is not "
                          "a permission denial: retry with a smaller limit or a named "
                          "list/folder/mailbox. If that also fails, check System Settings "
                          "> Privacy & Security > Automation.")}
    except Exception as exc:  # noqa: BLE001 — surface as a tool error, never raise
        return {"ok": False, "output": "", "error": f"{type(exc).__name__}: {exc}"}
    stdout = (getattr(out, "stdout", "") or "").strip()
    if int(getattr(out, "returncode", 1)) != 0:
        return {"ok": False, "output": stdout,
                "error": (getattr(out, "stderr", "") or stdout or "osascript failed").strip()}
    return {"ok": True, "output": stdout, "error": None}


def rows(output: str, width: int) -> list[list[str]]:
    """Split ROW_SEP / FIELD_SEP output into stripped fields, padded to ``width``."""
    out: list[list[str]] = []
    for row in (output or "").split(ROW_SEP):
        if not row.strip():
            continue
        parts = [p.strip() for p in row.split(FIELD_SEP, width - 1)]
        out.append(parts + [""] * (width - len(parts)))
    return out


__all__ = ["FIELD_SEP", "ROW_SEP", "appleevents_lock", "escape_applescript",
           "rows", "run_applescript"]
