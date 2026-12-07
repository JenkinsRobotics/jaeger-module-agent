"""Interactive terminal sessions — the stateful counterpart to
``terminal`` (tools/code.py), over background/pty_sessions.py. The agent
sees ONE tool, ``pty(action=...)``, over four functions:

  • pty_start(command)        — start a program on a PTY; returns a pty_id
  • pty_write(pty_id, data)   — type into it, get what it printed back
  • pty_read(pty_id)          — output since the last read
  • pty_close(pty_id)         — kill it and free the slot

``pty_start`` and ``pty_write`` both hand text to a shell, so both carry
``run_shell``'s gate exactly: the hardline guard, then PRIVILEGED
(tier 4) with the exact arguments shown, then the audit log.
``pty_read`` only returns output already produced (tier 0);
``pty_close`` kills a process the agent started (WRITE_LOCAL, like
``stop_background``).
"""

from __future__ import annotations

import tempfile
from typing import Any

from jaeger_os.core.safety.command_guard import hardline_guard
from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_agent.background.pty_sessions import PtySessionError, manager
from jaeger_agent.core.workspace import _audit, _require_layout
from jaeger_agent.util.tool_permissions import register_guarded_tool, scoped_permission


def _audit_quietly(event: str, fields: dict[str, Any]) -> None:
    try:
        _require_layout()
        _audit(event, fields)
    except Exception:  # noqa: BLE001 — no instance bound (standalone tests)
        pass


def _workdir() -> str:
    """The instance skills/ workspace, like run_python; a temp dir when
    no instance is bound."""
    try:
        workdir = _require_layout().skills_dir
        workdir.mkdir(parents=True, exist_ok=True)
        return str(workdir)
    except Exception:  # noqa: BLE001
        return tempfile.gettempdir()


def _call(fn, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except PtySessionError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — surface as a tool error, never raise
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@hardline_guard("command")
@scoped_permission(PermissionTier.PRIVILEGED, skill="shell", operation="pty_start")
def pty_start(command: str, wait_s: float = 0.5) -> dict[str, Any]:
    """Start ``command`` in a new interactive terminal session.

    Returns ``{ok, pty_id, running, exit_code, output, truncated}``."""
    _audit_quietly("pty_start", {"command": (command or "")[:500]})
    return _call(manager.start, command, cwd=_workdir(), wait_s=wait_s)


@hardline_guard("data")
@scoped_permission(PermissionTier.PRIVILEGED, skill="shell", operation="pty_write")
def pty_write(pty_id: str, data: str, enter: bool = True, wait_s: float = 0.5) -> dict[str, Any]:
    """Type ``data`` into a session and return what it printed."""
    _audit_quietly("pty_write", {"pty_id": pty_id, "data": (data or "")[:500]})
    return _call(manager.write, pty_id, data, enter=enter, wait_s=wait_s)


def pty_read(pty_id: str, wait_s: float = 0.2) -> dict[str, Any]:
    """Output a session printed since the last read."""
    return _call(manager.read, pty_id, wait_s=wait_s)


@requires_tier(PermissionTier.WRITE_LOCAL, skill="shell", operation="pty_close",
               summary="close an interactive terminal session")
def pty_close(pty_id: str) -> dict[str, Any]:
    """Kill a session's process group and free its slot."""
    return _call(manager.close, pty_id)


# ── Agent-facing tool wrapper ─────────────────────────────────────────
#
# One umbrella tool, not four: every registered tool's schema is in the
# default context, and that budget is nearly spent (test_default_runtime).
# Each action still passes its OWN gate above; the registry entry carries
# the strictest one.


@register_guarded_tool(name="pty", guarded=pty_start, dangerous=True, side_effect="write")
def _t_pty(action: str, pty_id: str = "", text: str = "", enter: bool = True) -> dict:
    """An INTERACTIVE terminal that stays open across calls (REPL,
    prompts, ssh); for a command that just runs, use terminal.
    `action`: "start" runs shell command `text`, returns a pty_id;
    "write" types `text` (+Enter unless enter=false) and returns the
    reply; "read" returns new output; "close" kills it. Always
    close. start/write ask the user first."""
    if action == "start":
        return pty_start(command=text)
    if action == "write":
        return pty_write(pty_id=pty_id, data=text, enter=enter)
    if action == "read":
        return pty_read(pty_id=pty_id)
    if action == "close":
        return pty_close(pty_id=pty_id)
    return {"error": f"unknown action {action!r}: use start, write, read or close"}


__all__ = ["pty_start", "pty_write", "pty_read", "pty_close"]
