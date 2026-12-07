"""Interactive terminal (PTY) sessions — stdlib only.

``processes.py`` runs detached, non-interactive jobs. This is the other
half: a program that prompts (a REPL, an installer, ``ssh``), which the
agent starts, writes to, reads from and closes across turns.

Bounds:
  • at most ``max_sessions`` live sessions; idle ones are reaped after
    ``idle_ttl_s`` so a forgotten session frees its slot;
  • one drain thread per session into a buffer capped at
    ``max_buffer_chars`` (oldest output dropped) — a chatty child can
    neither block on a full pipe nor grow memory without limit;
  • each child leads its own process group, killed SIGTERM then SIGKILL
    on ``close`` and, for every session, when the interpreter exits.

# ponytail: no sandbox wrapper, no per-session cwd and no window resize
# — add a cwd argument when a task needs a session outside the workspace.
"""

from __future__ import annotations

import atexit
import os
import select
import signal
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

try:
    import pty
except ImportError:  # Unix-only; importing this module must still work elsewhere
    pty = None  # type: ignore[assignment]


class PtySessionError(RuntimeError):
    """Invalid operation, capacity exhausted, or unknown session id."""


@dataclass
class _Session:
    pty_id: str
    command: str
    proc: subprocess.Popen
    master_fd: int
    last_activity: float = field(default_factory=time.time)
    buffer: str = ""
    read_cursor: int = 0
    dropped: bool = False       # unread output fell off the front of the buffer
    closed: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    reader: threading.Thread | None = None


class PtySessionManager:
    """A bounded pool of interactive PTY sessions."""

    def __init__(self, *, max_sessions: int = 4, idle_ttl_s: float = 600.0,
                 max_buffer_chars: int = 65_536) -> None:
        self._max_sessions = max(1, int(max_sessions))
        self._idle_ttl_s = float(idle_ttl_s)
        self._max_buffer_chars = max(1024, int(max_buffer_chars))
        self._lock = threading.RLock()
        self._sessions: dict[str, _Session] = {}

    # ── internals ────────────────────────────────────────────────────

    def _drain(self, s: _Session) -> None:
        while True:
            try:
                ready, _, _ = select.select([s.master_fd], [], [], 0.15)
                if not ready:
                    if s.closed or s.proc.poll() is not None:
                        break
                    continue
                chunk = os.read(s.master_fd, 4096)
            except (OSError, ValueError):   # EIO at child exit, EBADF after close
                break
            if not chunk:
                break
            with s.lock:
                s.buffer += chunk.decode("utf-8", errors="replace")
                overflow = len(s.buffer) - self._max_buffer_chars
                if overflow > 0:
                    s.buffer = s.buffer[overflow:]
                    s.dropped = s.dropped or overflow > s.read_cursor
                    s.read_cursor = max(0, s.read_cursor - overflow)
                s.last_activity = time.time()

    @staticmethod
    def _terminate(s: _Session) -> None:
        s.closed = True
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if s.proc.poll() is not None:
                break
            try:
                os.killpg(s.proc.pid, sig)   # pid == pgid: start_new_session
            except OSError:
                break
            try:
                s.proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                pass
        if s.reader is not None and s.reader is not threading.current_thread():
            s.reader.join(timeout=1.0)   # before the fd closes under its select()
        try:
            os.close(s.master_fd)
        except OSError:
            pass

    def _snapshot(self, s: _Session, max_chars: int = 8000) -> dict[str, Any]:
        exit_code = s.proc.poll()
        with s.lock:
            out = s.buffer[s.read_cursor:]
            s.read_cursor = len(s.buffer)
            truncated = s.dropped or len(out) > max_chars
            s.dropped = False
        return {"ok": True, "pty_id": s.pty_id, "running": exit_code is None,
                "exit_code": exit_code, "output": out[-max_chars:],
                "truncated": truncated}

    def _get(self, pty_id: str) -> _Session:
        with self._lock:
            s = self._sessions.get(pty_id)
        if s is None:
            raise PtySessionError(
                f"unknown terminal session {pty_id!r} (open: {self.open_ids() or 'none'})")
        s.last_activity = time.time()
        return s

    def _reap(self) -> None:
        """Kill and drop sessions idle past the TTL."""
        now = time.time()
        with self._lock:
            stale = [s for s in self._sessions.values()
                     if now - s.last_activity > self._idle_ttl_s]
            for s in stale:
                del self._sessions[s.pty_id]
        for s in stale:
            self._terminate(s)

    @staticmethod
    def _settle(wait_s: float) -> None:
        time.sleep(max(0.0, min(float(wait_s), 10.0)))

    # ── public API ───────────────────────────────────────────────────

    def open_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._sessions)

    def start(self, command: str, *, cwd: str | None = None,
              wait_s: float = 0.5) -> dict[str, Any]:
        """Start ``command`` under ``/bin/sh -c`` on a new PTY."""
        if pty is None:
            raise PtySessionError("interactive terminals are not supported on this system")
        cmd = (command or "").strip()
        if not cmd:
            raise PtySessionError("empty command")
        self._reap()
        with self._lock:
            live = [s for s in self._sessions.values() if s.proc.poll() is None]
            if len(live) >= self._max_sessions:
                raise PtySessionError(
                    f"{self._max_sessions} terminal sessions already open "
                    f"({', '.join(s.pty_id for s in live)}); close one first")
            # Exited sessions keep their slot only until the cap needs it.
            for s in [s for s in self._sessions.values() if s.proc.poll() is not None]:
                if len(self._sessions) >= self._max_sessions:
                    del self._sessions[s.pty_id]
                    self._terminate(s)

        master_fd, slave_fd = pty.openpty()
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONHOME", "__PYVENV_LAUNCHER__")}
        env.setdefault("TERM", "xterm-256color")
        try:
            proc = subprocess.Popen(
                ["/bin/sh", "-c", cmd], cwd=cwd, env=env,
                stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
                start_new_session=True, close_fds=True,
            )
        except Exception:
            os.close(master_fd)
            raise
        finally:
            os.close(slave_fd)

        s = _Session(pty_id=f"pty_{uuid.uuid4().hex[:8]}", command=cmd[:240],
                     proc=proc, master_fd=master_fd)
        s.reader = threading.Thread(target=self._drain, args=(s,),
                                    name=f"jaeger-{s.pty_id}", daemon=True)
        s.reader.start()
        with self._lock:
            self._sessions[s.pty_id] = s
        self._settle(wait_s)
        return self._snapshot(s)

    def write(self, pty_id: str, data: str, *, enter: bool = True,
              wait_s: float = 0.5) -> dict[str, Any]:
        """Type ``data`` into the session, then return what it printed."""
        s = self._get(pty_id)
        if s.proc.poll() is None:
            payload = str(data or "")
            if enter and not payload.endswith(("\n", "\r")):
                payload += "\n"
            try:
                os.write(s.master_fd, payload.encode("utf-8"))
            except OSError as exc:
                raise PtySessionError(f"could not write to {pty_id}: {exc}") from exc
            self._settle(wait_s)
        return self._snapshot(s)

    def read(self, pty_id: str, *, wait_s: float = 0.2) -> dict[str, Any]:
        """Output printed since the last read."""
        s = self._get(pty_id)
        if s.proc.poll() is None:
            self._settle(wait_s)
        return self._snapshot(s)

    def close(self, pty_id: str) -> dict[str, Any]:
        """Kill the session's process group and forget it."""
        with self._lock:
            s = self._sessions.pop(pty_id, None)
        if s is None:
            raise PtySessionError(
                f"unknown terminal session {pty_id!r} (open: {self.open_ids() or 'none'})")
        self._terminate(s)
        return self._snapshot(s)

    def close_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for s in sessions:
            self._terminate(s)


#: The Agent's one pool. Sessions die with the process: ``close_all`` runs
#: at interpreter exit, and the kernel hangs up (SIGHUP) every PTY whose
#: master closes if the process is killed outright.
manager = PtySessionManager()
atexit.register(manager.close_all)

__all__ = ["PtySessionError", "PtySessionManager", "manager"]
