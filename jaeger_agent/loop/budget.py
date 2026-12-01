"""Optional per-turn limits, independent of model/provider and body policy.

Inspired by JaegerAI's bounded turns; preserves this loop's changing-read
handling and checks before dispatch rather than after a whole action batch.
"""
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class TurnLimits:
    tool_calls: int = 24
    elapsed_s: float = 180.0
    tokens: int = 0  # zero means no aggregate-token cap


class TurnBudget:
    def __init__(self, limits: TurnLimits):
        self.limits = limits
        self.started = time.monotonic()
        self.calls = 0

    def exhausted(self, tokens: int = 0) -> str | None:
        if time.monotonic() - self.started >= self.limits.elapsed_s:
            return "turn time budget exhausted"
        if self.limits.tokens and tokens >= self.limits.tokens:
            return "turn token budget exhausted"
        return None

    def reserve_tool(self, tokens: int = 0) -> str | None:
        reason = self.exhausted(tokens)
        if reason:
            return reason
        if self.calls >= self.limits.tool_calls:
            return "turn tool budget exhausted"
        self.calls += 1
        return None
