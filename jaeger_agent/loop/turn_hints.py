"""Per-turn hints: what the model is told beside the owner's words.

Two sources, both optional and both silent when they have nothing to say:
a learning nudge (``learning_nudge.py``) and lessons recalled from earlier
failures and corrections (``memory/lessons.py``).

The hint rides at the end of the turn's user message, so the transcript
keeps the strict user/assistant alternation some local chat templates
require. It is plumbing: :func:`after_turn` takes it back off before the
turn returns, so it is never saved, shown or replayed.
"""

from __future__ import annotations

import json
from typing import Any

from .learning_nudge import LearningNudge, nudges_enabled

_OWNER_KINDS = frozenset({"", "turn", "primary", "voice"})


def _nudge(agent: Any) -> LearningNudge:
    state = getattr(agent, "_learning_nudge", None)
    if state is None:
        state = agent._learning_nudge = LearningNudge()
    return state


def hint_for_turn(agent: Any, user_message: str) -> str:
    """The text to append to this turn's user message, or ''."""
    notes = []
    try:
        from jaeger_agent.memory import lessons
        recalled = lessons.recall(user_message)
        if recalled:
            notes.append("Lessons from your earlier turns: " + " | ".join(recalled))
        from jaeger_agent.skill_registry import toolset_routing
        if toolset_routing.applies(agent):
            deferred = toolset_routing.deferred_note(
                agent.tool_names(), [t.name for t in agent.all_tools])
            if deferred:
                notes.append(deferred)
        if nudges_enabled():
            nudge = _nudge(agent).consume(agent.tool_names())
            if nudge:
                notes.append(nudge)
    except Exception:  # noqa: BLE001 — a hint must never break a turn
        return ""
    if not notes:
        return ""
    return ("\n\n[Reminder to yourself, not from the user; never mention it. "
            + " ".join(notes) + "]")


def _owner_turn() -> bool:
    """Only the owner's own message can be a correction: not a schedule,
    a helper's return, a Deep Think task or a channel sender."""
    from jaeger_agent.core.runtime_store import TASK_CONTEXT
    return ((TASK_CONTEXT.get() or {}).get("kind") or "") in _OWNER_KINDS


def _unrecovered_failures(agent: Any) -> list[str]:
    """Tools whose call failed this turn and never succeeded afterwards."""
    failed: list[str] = []
    for msg in agent._turn_messages:
        if msg.get("role") != "tool":
            continue
        try:
            result = json.loads(msg.get("content") or "")
        except (TypeError, ValueError):
            continue
        name = msg.get("name") or ""
        if (isinstance(result, dict) and result.get("ok") is False
                and result.get("error_type") != "cancelled"
                and name and name not in agent._turn_tool_successes
                and name not in failed):
            failed.append(name)
    return failed


def after_turn(agent: Any, user_message: str, user_msg: dict, hint: str) -> None:
    """Close the turn: take the hint back off the transcript, count the
    turn for the next nudge, and record a lesson if the turn holds one."""
    try:
        if hint:
            hinted = user_message + hint
            for msg in (user_msg, *reversed(agent.messages)):
                if msg.get("role") == "user" and msg.get("content") == hinted:
                    msg["content"] = user_message
        halt = agent.last_halt_reason
        # A turn refused before the model saw it (its message was rolled
        # back) taught nothing and is not counted.
        if not any(m is user_msg for m in agent._turn_messages):
            return
        if halt is None and nudges_enabled():
            _nudge(agent).record_turn(sum(
                len(m.get("tool_calls") or []) for m in agent._turn_messages
                if m.get("role") == "assistant"))
        from jaeger_agent.memory import lessons
        lessons.record_turn(user_message, halt_reason=halt,
                            failed_tools=_unrecovered_failures(agent),
                            owner_turn=_owner_turn())
    except Exception:  # noqa: BLE001 — bookkeeping must never break a turn
        pass


__all__ = ["after_turn", "hint_for_turn"]
