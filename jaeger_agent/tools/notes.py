"""Notes — three functions over Notes.app via ``osascript``, each one
serialised round-trip (util/appleevents.py).

  • search_notes(query="", folder=None, limit=20) — READ_ONLY. An empty
    query lists notes; a query matches note TITLES.
  • read_note(title, folder=None) — READ_ONLY.
  • create_note(title, body, folder="Notes") — EXTERNAL_EFFECT.

The agent sees ONE tool, ``notes(action=...)``, over these.

# ponytail: no edit/delete/move, no body-text search and no paging past
# `limit` — add when title search stops being enough to find a note.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Callable

from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_agent.util.tool_permissions import register_guarded_tool, scoped_permission
from jaeger_agent.util.appleevents import FIELD_SEP, escape_applescript, run_applescript

_TIMEOUT_S = 30.0
_MAX_BODY_CHARS = 8000

# JavaScript for Automation: ids + names arrive in two bulk calls, so a
# large library is filtered without one AppleEvent per note.
_SEARCH_JXA = """
function run(argv) {
    const app = Application("Notes");
    const folder = argv[0];
    const notes = folder ? app.folders.byName(folder).notes : app.notes;
    const ids = notes.id();
    const names = notes.name();
    if (ids.length !== names.length) throw Error("Notes changed during listing. Retry.");
    const query = argv[1].toLowerCase();
    const hits = [];
    for (let i = 0; i < ids.length; i++) {
        if (names[i].toLowerCase().includes(query)) hits.push({id:ids[i],title:names[i]});
    }
    const page = hits.slice(0, Number(argv[2]));
    for (const row of page) {
        const note = app.notes.byId(row.id);
        row.folder = folder || note.container().name();
        row.modified = note.modificationDate().toISOString();
    }
    return JSON.stringify({notes:page,total:hits.length});
}
"""


def _strip_html(raw: str) -> str:
    text = re.sub(r"<(?:br|div|p|li)[^>]*>", "\n", raw or "", flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return "\n".join(ln.rstrip() for ln in text.splitlines() if ln.strip()).strip()


def search_notes(
    query: str = "", folder: str | None = None, limit: int = 20,
    *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """List notes, or those whose title contains ``query`` (case-insensitive)."""
    capped = max(1, min(int(limit or 20), 60))
    query_clean = (query or "").strip()
    res = run_applescript(
        _SEARCH_JXA, target="notes", language="JavaScript", timeout_seconds=_TIMEOUT_S,
        argv=[(folder or "").strip(), query_clean, str(capped)], runner=runner,
    )
    if not res["ok"]:
        return {"listed": False, "error": res["error"]}
    try:
        page = json.loads(res["output"])
        notes, total = list(page["notes"]), int(page["total"])
    except (ValueError, KeyError, TypeError) as exc:
        return {"listed": False, "error": f"unreadable Notes reply: {exc}"}
    return {"listed": True, "query": query_clean, "count": len(notes),
            "total": total, "notes": notes}


def read_note(
    title: str, folder: str | None = None,
    *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Read the text of the first note titled exactly ``title``."""
    title_clean = (title or "").strip()
    if not title_clean:
        return {"read": False, "error": "empty title"}
    folder_clean = (folder or "").strip()
    folder_filter = (
        f'set targetFolders to {{folder "{escape_applescript(folder_clean)}"}}'
        if folder_clean else "set targetFolders to folders"
    )
    script = f"""
tell application "Notes"
    {folder_filter}
    repeat with f in targetFolders
        set matches to (every note of f whose name is "{escape_applescript(title_clean)}")
        if (count of matches) > 0 then
            set n to item 1 of matches
            return (name of f) & "{FIELD_SEP}" & (id of n) & "{FIELD_SEP}" & (body of n)
        end if
    end repeat
    return ""
end tell
""".strip()
    res = run_applescript(script, target="notes", timeout_seconds=_TIMEOUT_S, runner=runner)
    if not res["ok"]:
        return {"read": False, "error": res["error"]}
    if not res["output"]:
        return {"read": False, "error": f"no note titled {title_clean!r}"}
    parts = res["output"].split(FIELD_SEP, 2) + ["", ""]
    plain = _strip_html(parts[2])
    return {"read": True, "title": title_clean, "folder": parts[0].strip(),
            "id": parts[1].strip(), "content": plain[:_MAX_BODY_CHARS],
            "truncated": len(plain) > _MAX_BODY_CHARS}


def create_note(
    title: str, body: str, folder: str = "Notes",
    *, runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Create a note in ``folder``. Title and body are HTML-escaped."""
    title_clean = (title or "").strip()
    if not title_clean or len(title_clean) > 200:
        return {"created": False, "error": "title must be 1-200 characters"}
    body_clean = (body or "").strip()
    if len(body_clean) > 20_000:
        return {"created": False, "error": "body exceeds 20,000 characters"}
    lines = "<br>".join(html.escape(ln) for ln in body_clean.splitlines())
    note_html = f"<h1>{html.escape(title_clean)}</h1><div>{lines}</div>"
    folder_clean = (folder or "Notes").strip() or "Notes"
    script = f"""
tell application "Notes"
    set targetFolder to folder "{escape_applescript(folder_clean)}"
    set newNote to make new note at targetFolder with properties {{body:"{escape_applescript(note_html)}"}}
    return (name of targetFolder) & "{FIELD_SEP}" & (id of newNote)
end tell
""".strip()
    res = run_applescript(script, target="notes", timeout_seconds=_TIMEOUT_S, runner=runner)
    if not res["ok"]:
        return {"created": False, "error": res["error"]}
    parts = res["output"].split(FIELD_SEP) + [""]
    return {"created": True, "title": title_clean,
            "folder": parts[0].strip() or folder_clean, "id": parts[1].strip()}


# ── Agent-facing tool wrappers ────────────────────────────────────────
#
# One umbrella tool, not three: every registered tool's schema is in the
# default context, and that budget is nearly spent (test_default_runtime).
# Each action still passes its OWN gate, so searching and reading never prompt.


def _read_gate(operation: str, fn):
    return requires_tier(PermissionTier.READ_ONLY, skill="notes", operation=operation,
                         summary="read Notes.app notes")(fn)


_search, _read = _read_gate("search_notes", search_notes), _read_gate("read_note", read_note)


@scoped_permission(PermissionTier.EXTERNAL_EFFECT, skill="notes", operation="create_note")
def _create(title: str, body: str, folder: str = "") -> dict[str, Any]:
    return create_note(title=title, body=body, folder=folder or "Notes")


@register_guarded_tool(name="notes", guarded=_create, side_effect="external")
def _t_notes(action: str, title: str = "", body: str = "", folder: str = "") -> dict:
    """Apple Notes. `action`: "search" titles containing `title`
    (empty lists all); "read" the note titled exactly `title`;
    "create" a note `title` with plain-text `body`. `folder` is
    optional. create asks the user first."""
    if action == "search":
        return _search(query=title, folder=folder)
    if action == "read":
        return _read(title=title, folder=folder)
    if action == "create":
        return _create(title=title, body=body, folder=folder)
    return {"error": f"unknown action {action!r}: use search, read or create"}


__all__ = ["search_notes", "read_note", "create_note"]
