"""Lessons: what a failed turn or an owner correction taught, kept for later.

No model call. After a turn, a plain heuristic decides whether it holds a
lesson: the turn halted or left a tool failing, or the owner corrected the
agent ("from now on…", "that's not what I…"). The lesson is one fact in the
existing ``facts`` table (subject ``agent``, category ``lesson``, source
``reflection``), so it goes through the same write policy as any fact, shows
in the fact history, and stays out of the owner's own fact list. A lesson is
context only: it can never grant a permission.

On a later turn :func:`recall` returns the lessons whose original request
shares words with the new one. ``JAEGER_LESSONS=0`` turns both halves off.
Benchmark runs neither record nor recall.

This is the automatic counterpart of the ``reflect`` tool, which stays a
note the model chooses to write.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence

SUBJECT = "agent"
CATEGORY = "lesson"
SOURCE = "reflection"

_CORRECTION_RE = re.compile(
    r"\b(?:from now on|don'?t do|do not do|stop doing|never do|not readable|lead with the answer|"
    r"why didn'?t you|why did you|i (?:was )?asking you to|not do more research|instead of|"
    r"wrong\b|nope\b|that'?s not what i|always remember to|please always|prefer (?:short|concise|direct))\b",
    re.IGNORECASE,
)
# Halts that say nothing about the approach: the owner stopped the turn, or
# the model ran out of room.
_NOT_A_LESSON = frozenset({"interrupted", "context_overflow", "thinking_exhausted", "empty_response"})
_WORD_RE = re.compile(r"[a-z0-9_]{3,}")
_STOPWORDS = frozenset({
    "the", "and", "for", "you", "your", "that", "this", "with", "what", "why",
    "how", "can", "could", "would", "please", "from", "not", "now", "did",
    "does", "are", "was", "have", "has", "into", "then", "about", "there",
})


def lessons_enabled() -> bool:
    from jaeger_agent.memory import memory as mem
    from jaeger_agent.memory import sqlite_store
    return (os.environ.get("JAEGER_LESSONS", "1").strip() != "0"
            and sqlite_store.is_bound()
            and mem.current_memory_source() != "benchmark")


def is_owner_correction(prompt: str) -> bool:
    clean = " ".join((prompt or "").split())
    return len(clean) >= 12 and bool(_CORRECTION_RE.search(clean))


def lesson_for_turn(prompt: str, *, halt_reason: str | None = None,
                    failed_tools: Sequence[str] = (),
                    owner_turn: bool = True) -> tuple[str, str] | None:
    """The lesson a finished turn holds, as ``(kind, text)``, or None.

    A failure outranks a correction: it is the stronger signal."""
    clean = " ".join((prompt or "").split())[:180]
    if not clean:
        return None
    halted = bool(halt_reason) and halt_reason not in _NOT_A_LESSON
    if halted or failed_tools:
        ended = f"ended with {halt_reason[:120]}" if halted else "left a tool failing"
        tools = f" Failed tools: {', '.join(failed_tools[:5])}." if failed_tools else ""
        return "failure", (
            f"On '{clean[:120]}' the turn {ended}.{tools} Next time check "
            "prerequisites first, do not repeat an identical failing call, "
            "and say plainly when something cannot be done.")
    if owner_turn and is_owner_correction(clean):
        return "correction", f"The owner corrected you: '{clean}'. Apply it when a similar request comes up."
    return None


def record_turn(prompt: str, *, halt_reason: str | None = None,
                failed_tools: Sequence[str] = (), owner_turn: bool = True) -> str:
    """Record the turn's lesson, if it has one. Returns the kind, or ''.

    Never raises: a lesson is best-effort and must not break a turn."""
    try:
        if not lessons_enabled():
            return ""
        lesson = lesson_for_turn(prompt, halt_reason=halt_reason,
                                 failed_tools=failed_tools, owner_turn=owner_turn)
        if lesson is None:
            return ""
        kind, text = lesson
        clean = " ".join(prompt.split())[:180]
        from jaeger_agent.memory import memory as mem
        # The same request failing again replaces its lesson instead of piling up.
        key = f"lesson_{kind}_{hashlib.sha1(clean.lower().encode()).hexdigest()[:10]}"
        # ``note`` holds the request the lesson came from: recall matches on it.
        mem.remember(key, text, category=CATEGORY, source=SOURCE,
                     subject=SUBJECT, tags=[kind, *failed_tools[:3]], note=clean)
        return kind
    except Exception:  # noqa: BLE001 — includes the fact policy refusing the text
        return ""


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall((text or "").lower())) - _STOPWORDS


def recall(query: str, *, limit: int = 2) -> list[str]:
    """Lessons from requests that share at least two words with ``query``,
    closest first, then newest. Never raises."""
    # ponytail: word overlap over every lesson row, and lessons are never
    # pruned. Rank by embedding (the episodic store has one) and expire old
    # rows once an instance holds more than a few hundred lessons.
    try:
        if not lessons_enabled():
            return []
        wanted = _words(query)
        if len(wanted) < 2:
            return []
        from jaeger_agent.memory import sqlite_store
        rows = sqlite_store.connection().execute(
            "SELECT value, note, updated_at FROM facts "
            "WHERE subject = ? AND category = ? AND source = ?",
            (SUBJECT, CATEGORY, SOURCE),
        ).fetchall()
        scored = []
        for row in rows:
            shared = len(wanted & _words(row["note"]))
            if shared >= 2:
                scored.append((shared, row["updated_at"], row["value"]))
        scored.sort(reverse=True)
        return [value[:400] for _, _, value in scored[:max(1, limit)]]
    except Exception:  # noqa: BLE001
        return []


__all__ = ["is_owner_correction", "lesson_for_turn", "lessons_enabled", "recall", "record_turn"]
