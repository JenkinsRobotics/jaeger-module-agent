"""Reminders — three functions over Reminders.app via AppleScript, each one
serialised ``osascript`` round-trip (util/appleevents.py).

  • list_reminders(list_name=None, include_completed=False, limit=40) — READ_ONLY.
  • create_reminder(title, list_name=None, due=None, notes=None) — EXTERNAL_EFFECT.
  • complete_reminder(title, list_name=None) — EXTERNAL_EFFECT.

The agent sees ONE tool, ``reminders(action=...)``, over these.

# ponytail: no delete/edit, no list-of-lists action (each reminder row
# already names its list), and no remindctl/EventKit fast path — add
# when Reminders.app's AppleScript proves too slow on a large library.
# The tool does not expose notes / include_completed / limit (schema
# budget); the functions take them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_agent.util.tool_permissions import register_guarded_tool, scoped_permission
from jaeger_agent.util.appleevents import (
    FIELD_SEP, ROW_SEP, escape_applescript, rows, run_applescript,
)

_TIMEOUT_S = 20.0


def _target_lists(list_name: str | None) -> str:
    name = (list_name or "").strip()
    if name:
        return f'set targetLists to {{list "{escape_applescript(name)}"}}'
    return "set targetLists to lists"


def list_reminders(
    list_name: str | None = None, include_completed: bool = False, limit: int = 40,
    *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """List reminders (open ones unless ``include_completed``), at most ``limit``."""
    capped = max(1, min(int(limit or 40), 100))
    completed_clause = "" if include_completed else " whose completed is false"
    script = f"""
tell application "Reminders"
    {_target_lists(list_name)}
    set rows to {{}}
    repeat with l in targetLists
        set lName to name of l
        repeat with r in (every reminder of l{completed_clause})
            if (count of rows) >= {capped} then exit repeat
            set rId to ""
            try
                set rId to id of r
            end try
            set rName to ""
            try
                set rName to name of r
            end try
            set rDone to "false"
            try
                if completed of r then set rDone to "true"
            end try
            set rDue to ""
            try
                if due date of r is not missing value then set rDue to ((due date of r) as «class isot» as string)
            end try
            set end of rows to (lName & "{FIELD_SEP}" & rId & "{FIELD_SEP}" & rName & "{FIELD_SEP}" & rDone & "{FIELD_SEP}" & rDue)
        end repeat
        if (count of rows) >= {capped} then exit repeat
    end repeat
    set AppleScript's text item delimiters to "{ROW_SEP}"
    return rows as text
end tell
""".strip()
    res = run_applescript(script, target="reminders", timeout_seconds=_TIMEOUT_S, runner=runner)
    if not res["ok"]:
        return {"listed": False, "error": res["error"]}
    items = [
        {"list": f[0], "id": f[1], "title": f[2], "completed": f[3] == "true", "due": f[4]}
        for f in rows(res["output"], 5)
    ]
    return {"listed": True, "count": len(items), "reminders": items}


def create_reminder(
    title: str, list_name: str | None = None, due: str | None = None,
    notes: str | None = None, *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Create a reminder on ``list_name`` (default list if omitted).
    ``due`` is an ISO date or datetime string."""
    title_clean = (title or "").strip()
    if not title_clean or len(title_clean) > 200:
        return {"created": False, "error": "title must be 1-200 characters"}
    due_dt = None
    if due and due.strip():
        try:
            due_dt = datetime.fromisoformat(due.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            return {"created": False, "error": f"could not parse due: {exc}"}
        if due_dt.tzinfo is not None:
            due_dt = due_dt.astimezone().replace(tzinfo=None)

    list_clean = (list_name or "").strip()
    list_expr = f'list "{escape_applescript(list_clean)}"' if list_clean else "default list"
    props = [f'name:"{escape_applescript(title_clean)}"']
    if notes and notes.strip():
        props.append(f'body:"{escape_applescript(notes.strip()[:1000])}"')
    due_block = ""
    if due_dt is not None:
        # Built field by field: a `date "..."` literal is locale-dependent.
        # Day goes to 1 first so e.g. Jan 31 -> Feb never overflows a month.
        due_block = (
            "set dueDate to current date\n"
            "set day of dueDate to 1\n"
            f"set year of dueDate to {due_dt.year}\n"
            f"set month of dueDate to {due_dt.month}\n"
            f"set day of dueDate to {due_dt.day}\n"
            f"set time of dueDate to {due_dt.hour * 3600 + due_dt.minute * 60 + due_dt.second}\n"
        )
        props.append("due date:dueDate")
    script = f"""
{due_block}tell application "Reminders"
    set targetList to {list_expr}
    set newRem to make new reminder at end of reminders of targetList with properties {{{", ".join(props)}}}
    return (name of targetList) & "{FIELD_SEP}" & (id of newRem)
end tell
""".strip()
    res = run_applescript(script, target="reminders", timeout_seconds=_TIMEOUT_S, runner=runner)
    if not res["ok"]:
        return {"created": False, "error": res["error"]}
    made = (rows(res["output"], 2) or [[list_clean, ""]])[0]
    return {"created": True, "title": title_clean, "list": made[0], "id": made[1],
            "due": due_dt.isoformat() if due_dt else ""}


def complete_reminder(
    title: str, list_name: str | None = None,
    *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Mark the first open reminder named exactly ``title`` complete."""
    title_clean = (title or "").strip()
    if not title_clean:
        return {"completed": False, "error": "empty title"}
    script = f"""
tell application "Reminders"
    {_target_lists(list_name)}
    repeat with l in targetLists
        set matches to (every reminder of l whose completed is false and name is "{escape_applescript(title_clean)}")
        if (count of matches) > 0 then
            set completed of (item 1 of matches) to true
            return "completed" & "{FIELD_SEP}" & (name of l)
        end if
    end repeat
    return "not_found"
end tell
""".strip()
    res = run_applescript(script, target="reminders", timeout_seconds=_TIMEOUT_S, runner=runner)
    if not res["ok"]:
        return {"completed": False, "error": res["error"]}
    if not res["output"].startswith("completed"):
        return {"completed": False, "error": f"no open reminder named {title_clean!r}"}
    return {"completed": True, "title": title_clean,
            "list": res["output"].partition(FIELD_SEP)[2].strip()}


# ── Agent-facing tool wrappers ────────────────────────────────────────
#
# One umbrella tool, not three: every registered tool's schema is in the
# default context, and that budget is nearly spent (test_default_runtime).
# Each action still passes its OWN gate, so listing never prompts.


_list = requires_tier(PermissionTier.READ_ONLY, skill="reminders", operation="list_reminders",
                      summary="read Reminders.app reminders")(list_reminders)


@scoped_permission(PermissionTier.EXTERNAL_EFFECT, skill="reminders", operation="create_reminder")
def _create(title: str, list_name: str = "", due: str = "") -> dict[str, Any]:
    return create_reminder(title=title, list_name=list_name, due=due)


@scoped_permission(PermissionTier.EXTERNAL_EFFECT, skill="reminders", operation="complete_reminder")
def _complete(title: str, list_name: str = "") -> dict[str, Any]:
    return complete_reminder(title=title, list_name=list_name)


@register_guarded_tool(name="reminders", guarded=_create, side_effect="external")
def _t_reminders(action: str, title: str = "", list_name: str = "", due: str = "") -> dict:
    """Apple Reminders. `action`: "list" open reminders (one
    `list_name` or all); "create" `title`, optional ISO `due`
    ("2026-07-16T14:00"); "complete" the reminder titled exactly
    `title`. create/complete ask the user first."""
    if action == "list":
        return _list(list_name=list_name)
    if action == "create":
        return _create(title=title, list_name=list_name, due=due)
    if action == "complete":
        return _complete(title=title, list_name=list_name)
    return {"error": f"unknown action {action!r}: use list, create or complete"}


__all__ = ["list_reminders", "create_reminder", "complete_reminder"]
