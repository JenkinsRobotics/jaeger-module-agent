"""Transcript repair and halt reporting; all exits leave provider-valid history.

Internal routines receive the existing agent explicitly. No mixin, global
agent or second runtime owns the turn. Public entry points remain on JaegerAgent.
"""
from __future__ import annotations
from jaeger_agent.schemas.message_types import Message
from .support import _stringify

def _append_message(self, msg: Message) -> None:
    """Append to the conversation AND the per-turn record. Every
    in-turn append goes through here so the two stay in lockstep."""
    self.messages.append(msg)
    self._turn_messages.append(msg)
    self.callbacks.on_checkpoint(self.messages)


def _pop_message(self) -> None:
    """Remove the most recent in-turn message from both records.
    Used by the length-retry path (synthetic nudge turns) and the
    pre-flight overflow rollback."""
    if self._turn_messages:
        tail = self._turn_messages.pop()
        # The same object is the conversation tail unless something
        # exotic mutated history mid-turn; guard rather than assume.
        if self.messages and self.messages[-1] is tail:
            self.messages.pop()
        elif tail in self.messages:
            self.messages.remove(tail)


def _close_dangling_tool_calls(self, reason: str) -> None:
    """Append synthetic tool results for any tool calls in this
    turn that never got one.

    An assistant message whose ``tool_calls`` lack matching tool
    results is a transcript poison pill: OpenAI and Anthropic both
    400 on the NEXT call, and since the broken pair sits at the
    recent end of history (the trim drops oldest-first), every
    subsequent turn fails identically until restart. This runs on
    every early exit — interrupt, backstop halt, exception — so
    the next turn always formats cleanly.

    Only the LAST assistant message can be partially serviced
    (dispatch is sequential within an iteration), and its results
    land in call order, so the un-serviced calls are exactly the
    tail beyond the appended result count.
    """
    last_assistant: Message | None = None
    results_after = 0
    for msg in self._turn_messages:
        role = msg.get("role")
        if role == "assistant" and (msg.get("tool_calls") or []):
            last_assistant = msg
            results_after = 0
        elif role == "tool" and last_assistant is not None:
            results_after += 1
    if last_assistant is None:
        return
    pending = (last_assistant.get("tool_calls") or [])[results_after:]
    for tc in pending:
        self._append_message({
            "role": "tool",
            "tool_call_id": tc.get("id") or "",
            "name": tc.get("name") or "",
            "content": _stringify({
                "ok": False,
                "error": f"not executed — {reason}",
                "error_type": "cancelled",
                "retryable": False,
            }),
        })


def _apply_mutation_footer(self, text: str) -> str:
    """Append a verifier footer when file mutations failed this
    turn and were never superseded — the model may still CLAIM the
    edits landed, and the operator deserves the contradiction in
    the same breath (Hermes file-mutation-verifier pattern)."""
    if not self._failed_mutations or not text:
        return text
    notes = "; ".join(
        f"{tool}({path or '?'}): {err}"
        for (tool, path), err in list(self._failed_mutations.items())[:4]
    )
    return (
        f"{text}\n\n[file-ops warning: "
        f"{len(self._failed_mutations)} file operation(s) did NOT "
        f"land — {notes}. Verify before trusting any claim of "
        f"success above.]"
    )


def _halt_turn(self) -> str:
    """Common early-exit path: repair the transcript (synthetic
    results for un-dispatched tool calls), then hand back the best
    available text for this turn."""
    self._discard_pending_nudge()
    self._close_dangling_tool_calls(
        self.last_halt_reason or "turn halted"
    )
    return self._final_text_or_halt()


def _discard_pending_nudge(self) -> None:
    """Remove the synthetic nudge (post-tool OR verify-gate) from
    history once the model has answered it (or the turn is bailing).
    A nudge is plumbing, not user-authored content — it must never
    persist."""
    if not self._nudge_pending:
        return
    self._nudge_pending = False
    expected = self._pending_nudge_text
    self._pending_nudge_text = None
    tail = self._turn_messages[-1] if self._turn_messages else None
    if (tail is not None and expected is not None
            and tail.get("content") == expected):
        self._pop_message()


def _wind_down_summary(self) -> str:
    """Iteration budget exhausted: ask the model — WITHOUT tools —
    to summarise progress in one short reply. The synthetic prompt
    comes back off the history; the summary stays as the turn's
    final assistant message. Any failure degrades to the plain
    halt path."""
    self._close_dangling_tool_calls(self.last_halt_reason or "budget")
    self._append_message({
        "role": "user", "content": self._WIND_DOWN_PROMPT,
    })
    self.callbacks.on_thinking(
        "[iteration budget exhausted — asking the model to wrap up]"
    )
    prev_locked = self._tools_filter_locked
    prev_tools = self._all_tools
    self._tools_filter_locked = True
    self._all_tools = []
    try:
        msg = self._one_model_step()
    except Exception:  # noqa: BLE001 — grace call is best-effort
        msg = None
    finally:
        self._tools_filter_locked = prev_locked
        self._all_tools = prev_tools
        self._pop_message()  # the synthetic wind-down prompt
    text = ((msg or {}).get("content") or "").strip()
    if text:
        text = self._apply_mutation_footer(text)
        summary = {"role": "assistant", "content": text}
        self._append_message(summary)
        self.callbacks.on_step(self.last_iteration_count + 1, summary)
        return text
    return self._halt_turn()
