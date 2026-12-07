"""Cron-style scheduling skills.

  • schedule_prompt(cron_expr, prompt, name) — add a recurring prompt
  • list_schedules()                         — see what's active
  • cancel_schedule(name)                    — remove one
  • complete_schedule(name)                  — the owner confirmed it; done

Persisted in <instance>/memory/schedules.jsonl, fired by CronRunner.
"""

from __future__ import annotations

from typing import Any

from jaeger_agent.memory import memory as mem
from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_os.core.tools.tool_registry import register_tool_from_function


@requires_tier(
    PermissionTier.WRITE_LOCAL,
    skill="scheduling", operation="schedule_prompt",
    summary="schedule a prompt for autonomous execution",
)
def schedule_prompt(cron_expr: str = "", prompt: str = "",
                    name: str | None = None,
                    in_minutes: float | None = None,
                    at: str | None = None,
                    if_missed: str = "") -> dict[str, Any]:
    """Schedule a prompt to fire later — once, or on a recurring cron.

    ONE-SHOT ("remind me in 5 minutes" / "at 22:45" / "tomorrow 7am"):
    pass ``in_minutes=5`` (relative — no date math needed) or
    ``at="2026-07-07T22:45"`` (ISO local time). It fires exactly once,
    then completes itself. Do NOT build a cron expression for one-shot
    intent — ``*/5 * * * *`` means EVERY 5 minutes, forever.

    RECURRING ("every morning at 7:30" / "every Friday 5pm"): pass a
    standard 5-field ``cron_expr`` — "30 7 * * *", "0 17 * * 5". For an
    absolute ``at`` or ``cron_expr``, call ``get_time`` first so the
    time is anchored to the real current wall clock.

    Gated at WRITE_LOCAL: a scheduled prompt mutates durable on-disk
    state AND will fire autonomously later. Effects-of-effects matter
    here — a scheduled "open Safari + email me the news" turn can run
    while the operator is asleep, so the creation step asks for
    confirmation up front. (Each fired run is itself a fresh turn that
    re-passes through the tier ladder for its own tool calls.)

    The scheduled prompt fires in the same agent loop a fresh user turn
    would; tool results, memory updates, and TTS all behave the same.

    ``if_missed`` covers the agent being off or busy at the due time:
    empty fires once, late; ``"skip:600"`` drops a run more than 600
    seconds late; ``"catch_up:3"`` replays up to 3 missed cron runs.
    """
    try:
        if in_minutes is not None:
            from datetime import datetime, timedelta
            when = (datetime.now().astimezone()
                    + timedelta(minutes=float(in_minutes)))
            at = when.isoformat(timespec="seconds")
        row = mem.add_schedule(cron_expr=cron_expr, prompt=prompt,
                               name=name, at=at, missed_runs=if_missed)
    except Exception as exc:
        return {"scheduled": False, "error": str(exc)}
    return {"scheduled": True, **row}


def list_schedules() -> dict[str, Any]:
    """List every active scheduled prompt with its next-run timestamp.

    Read-only — stays at the default READ_ONLY tier (no decorator)."""
    rows = mem.list_schedules()
    return {"count": len(rows), "schedules": rows}


@requires_tier(
    PermissionTier.WRITE_LOCAL,
    skill="scheduling", operation="cancel_schedule",
    summary="cancel a scheduled prompt",
)
def cancel_schedule(name: str) -> dict[str, Any]:
    """Remove a previously-scheduled prompt by name.

    Gated at WRITE_LOCAL (matches ``schedule_prompt``) — a stray
    cancellation can silently break an automation the operator
    depends on, so it gets the same prompt-before-mutation treatment
    as creation."""
    ok = mem.cancel_schedule(name)
    return {"cancelled": ok, "name": name}


def complete_schedule(name: str) -> dict[str, Any]:
    """Mark a scheduled reminder as done because the owner confirmed it.

    Not gated: it only stops future runs of one schedule, which is the
    safe direction, and it is the owner's own confirmation that triggers
    it. Asking for approval to stop reminding is what kept a reminder
    looping with no way to close it."""
    from jaeger_agent.core.runtime_store import TASK_CONTEXT
    if (TASK_CONTEXT.get() or {}).get("kind") == "scheduled":
        # A reminder cannot confirm itself: only a later turn from the owner can.
        return {"completed": False, "name": name,
                "error": "Deliver the reminder and wait. Only the owner's own reply can confirm it."}
    ok = mem.complete_schedule(name)
    return {"completed": ok, "name": name}


@register_tool_from_function(name="schedule_prompt")
def _t_schedule_prompt(cron_expr: str = "", prompt: str = "",
                       name: str | None = None,
                       in_minutes: float | None = None,
                       at: str | None = None,
                       if_missed: str = "") -> dict:
    """Schedule a prompt / reminder / timer. One-shot: in_minutes=N or
    at="ISO time" (fires once, completes itself). Recurring: cron_expr
    ("30 7 * * *"). Never use cron for one-shot intent. if_missed:
    "skip:600" drops a run over 600 s late; "catch_up:3" replays up to
    3 missed cron runs."""
    return schedule_prompt(cron_expr=cron_expr, prompt=prompt, name=name,
                           in_minutes=in_minutes, at=at, if_missed=if_missed)


@register_tool_from_function(name="list_schedules")
def _t_list_schedules() -> dict:
    """List every active scheduled prompt."""
    return list_schedules()


@register_tool_from_function(name="cancel_schedule")
def _t_cancel_schedule(name: str) -> dict:
    """Cancel a previously-scheduled prompt by name."""
    return cancel_schedule(name=name)


@register_tool_from_function(name="complete_schedule")
def _t_complete_schedule(name: str) -> dict:
    """Mark a scheduled reminder done, ONLY after the owner replies to
    confirm it ("done", "got it", "I did that", "stop reminding me"). Never
    call it in the turn that delivers the reminder. The name is in the
    reminder's "[Scheduled: name]" line."""
    return complete_schedule(name=name)
