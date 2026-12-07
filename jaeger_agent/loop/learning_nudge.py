"""Learning nudges: a quiet reminder to keep what a conversation taught.

After a turn that took four or more tool calls, the next turn carries a hint
to turn the workflow into a skill if it is reusable. Every eighth completed
turn it carries a hint to save durable facts. Each hint names a real tool
and is only given when the agent can see that tool.

This does not overlap ``background/skill_review.py``: that improves a skill
that already exists from its use notes; this asks whether a new one is
worth proposing. ``JAEGER_NUDGE_ENABLED=0`` turns it off.
"""

from __future__ import annotations

import os
from collections.abc import Collection
from dataclasses import dataclass

TOOL_THRESHOLD = 4   # tool calls in one turn that suggest a reusable workflow
TURN_INTERVAL = 8    # completed turns between memory reminders

SKILL_TOOL = "propose_deep_think_task"
MEMORY_TOOL = "remember"


def nudges_enabled() -> bool:
    return os.environ.get("JAEGER_NUDGE_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")


@dataclass
class LearningNudge:
    """One conversation's nudge state. Lives on its agent."""

    turns_since_memory_nudge: int = 0
    pending_skill: bool = False
    pending_memory: bool = False

    def record_turn(self, tool_calls: int) -> None:
        """Count a turn that finished cleanly. Halted turns are not counted."""
        self.turns_since_memory_nudge += 1
        if tool_calls >= TOOL_THRESHOLD:
            self.pending_skill = True
        if self.turns_since_memory_nudge >= TURN_INTERVAL:
            self.pending_memory = True

    def consume(self, tool_names: Collection[str]) -> str:
        """Return the pending hint for the next turn, and clear it."""
        parts = []
        if self.pending_skill:
            self.pending_skill = False
            if SKILL_TOOL in tool_names:
                parts.append(
                    "If the multi-step work in your last turn is reusable, "
                    f"propose it as a skill with {SKILL_TOOL}.")
        if self.pending_memory:
            self.pending_memory = False
            self.turns_since_memory_nudge = 0
            if MEMORY_TOOL in tool_names:
                parts.append(
                    "If durable owner preferences or project facts came up "
                    f"recently, save them with {MEMORY_TOOL}.")
        return " ".join(parts)


__all__ = ["LearningNudge", "nudges_enabled", "TOOL_THRESHOLD", "TURN_INTERVAL"]
