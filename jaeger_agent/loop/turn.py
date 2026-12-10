"""Turn lifecycle, verification and completion. The facade owns per-conversation state.

Internal routines receive the existing agent explicitly. No mixin, global
agent or second runtime owns the turn. Public entry points remain on JaegerAgent.
"""
from __future__ import annotations
from typing import Any
from jaeger_agent.core.cancellation import current_cancellation
from jaeger_agent.loop.interrupt import AgentInterrupted
from jaeger_agent.loop import turn_hints, verify_gate
from jaeger_agent.loop.convergence import TurnConvergence
from jaeger_agent.loop.loop_backstop import (
    call_signature,
    loop_halt_reason,
)
from jaeger_agent.util.context_guard import ContextOverflow
from .support import _looks_multistep, _stringify

def run_turn(self, user_message: str, *, content: Any = None) -> str:
    """Run one conversational turn end-to-end.

    Appends the user message, then loops:

      1. Format the conversation through the adapter.
      2. Call the model (interruptibly).
      3. Parse the response into an internal ``Message``.
      4. Append the assistant message.
      5. If no tool calls, return its text — turn done.
      6. Otherwise dispatch each tool call, append a tool result,
         then loop.

    Stops cleanly on cancel (``AgentInterrupted``), on the loop
    backstop (identical-call / semantic-failure / runaway-total),
    on ``max_iterations``, or when the model returns a turn with no
    tool calls.

    **Exception contract.** ``self.messages`` is left well-formed
    on EVERY exit path — including raises. A transcript with a
    dangling assistant ``tool_calls`` (no matching tool results)
    or an orphaned user message makes cloud providers 400 on every
    subsequent call, turning one bad turn into a permanently mute
    session. So:

      * pre-flight :class:`ContextOverflow` (nothing reached the
        model yet) rolls the user message back off the history and
        re-raises — the caller surfaces it, the next turn starts
        from the pre-turn transcript;
      * mid-turn ``ContextOverflow`` degrades to a clean halt —
        un-dispatched tool calls get synthetic "not executed"
        results, an explanatory assistant message is appended, and
        its text is returned (no raise);
      * any other exception repairs the transcript the same way,
        appends a ``[turn failed: …]`` assistant note, then
        re-raises for the caller to surface.
    """
    # Fresh per-turn state. Counters from a previous turn would
    # falsely trip the backstop on the second message of a session.
    self._call_signature_counts.clear()
    self._failure_signature_counts.clear()
    self._read_result_hashes.clear()
    if current_cancellation() is None:
        self._interrupt_event.clear()
    self._turn_messages = []
    self._post_tool_nudge_used = False
    self._nudge_pending = False
    self._pending_nudge_text = None
    self._turn_tool_successes.clear()
    self._verify_nudge_used = False
    self._convergence = TurnConvergence(user_message)
    self._failed_mutations.clear()
    self.last_halt_reason = None
    self.last_iteration_count = 0
    self.last_skip_final = False
    self.last_prompt_tokens = 0
    self.last_completion_tokens = 0
    self.last_ttft_s = None

    from .budget import TurnBudget
    self._turn_budget = TurnBudget(self.turn_limits) if self.turn_limits else None

    # Pick up tools registered since construction (a skill
    # activated mid-session) so they're visible AND dispatchable
    # without rebuilding the agent. No-op for explicit ``tools=``
    # agents.
    self._refresh_tool_catalog()

    # Per-turn dedupe trackers in tool modules (file_read's
    # "unchanged since last read" suppression in particular). The
    # legacy pydantic-ai loop reset this implicitly via its own
    # turn lifecycle; Phase-9 has to do it here or a *legitimate*
    # next-turn read of the same file returns an empty-stub result.
    if self._turn_start_hook is not None:
        try:
            self._turn_start_hook()
        except Exception:  # noqa: BLE001 — a host hook must not break a turn
            pass

    # Auto-load-on-intent: open the toolsets the owner's words call for
    # before the first model call (opt-in, JAEGER_TOOLSET_SCOPING=route).
    from jaeger_agent.skill_registry import toolset_routing
    if toolset_routing.applies(self):
        self._routed_toolsets.update(toolset_routing.route(user_message))

    # ponytail: hints ride on a text message only; a turn with attached
    # content (image, audio) gets none. Add a text part if that matters.
    hint = turn_hints.hint_for_turn(self, user_message) if content is None else ""
    user_msg = {
        "role": "user",
        "content": user_message + hint if content is None else content,
    }
    self._append_message(user_msg)
    self._turn_active = True
    try:
        return self._run_turn_inner(user_message)
    except ContextOverflow:
        if len(self._turn_messages) <= 1:
            # Pre-flight refusal — the model never saw this turn.
            # Roll the user message back so a too-big prompt isn't
            # sticky: with it left in place, every later turn
            # re-fails on the same un-trimmable history.
            self._pop_message()
            raise
        # Mid-turn: tool results already landed, the in-flight turn
        # itself outgrew the window. Halt cleanly instead of
        # raising — side effects happened, the operator deserves an
        # answer that says so rather than a backtrace.
        self._discard_pending_nudge()
        self._close_dangling_tool_calls("context overflow mid-turn")
        self.last_halt_reason = "context_overflow"
        note = (
            "[I had to stop mid-task: the conversation plus tool "
            "results no longer fit the model's context window. "
            "The work done so far is recorded above.]"
        )
        self._append_message({"role": "assistant", "content": note})
        return note
    except AgentInterrupted:
        # Belt-and-braces: ``_one_model_step`` converts interrupts
        # to a halt internally, but a stray raise (custom adapter)
        # must not leave the transcript broken.
        self.last_halt_reason = "interrupted"
        return self._halt_turn()
    except Exception as exc:
        # Adapter chain exhausted, dispatch-layer crash, anything
        # unexpected: repair the transcript so the NEXT turn can
        # format cleanly, leave a visible failure note, then let
        # the caller surface the error.
        self._discard_pending_nudge()
        self._close_dangling_tool_calls(
            f"turn failed ({type(exc).__name__})"
        )
        if self.last_halt_reason is None:
            self.last_halt_reason = f"error: {type(exc).__name__}"
        note = f"[turn failed: {type(exc).__name__}: {exc}]"
        self._append_message({"role": "assistant", "content": note[:500]})
        raise
    finally:
        turn_hints.after_turn(self, user_message, user_msg, hint)
        with self._steer_lock:
            self._turn_active = False
            # A receipt-bearing host owns a normal queued fallback for guidance
            # that missed the final model step. Do not replay it a second time.
            self._steer_queue = [item for item in self._steer_queue if isinstance(item, str)]


def _run_turn_inner(self, user_message: str) -> str:
    """The actual loop body — see :meth:`run_turn` for the contract."""
    tool_calls_made = 0
    for iteration in range(1, self.max_iterations + 1):
        self.last_iteration_count = iteration

        if self._turn_budget:
            reason = self._turn_budget.exhausted(self.last_prompt_tokens + self.last_completion_tokens)
            if reason:
                self.last_halt_reason = reason
                return self._halt_turn()
        if self.last_halt_reason and "budget exhausted" in self.last_halt_reason:
            return self._halt_turn()

        if self._interrupt_event.is_set():
            self.last_halt_reason = "interrupted"
            break

        # One turn can hold several model calls and they all feed the
        # same listener. A line break tells it where one ends, so the
        # voice never glues "…check." onto the next call's first word.
        if iteration > 1:
            self.callbacks.on_stream_delta("\n")

        # Deliver any mid-turn steering before the model step so
        # the very next call sees the user's course correction.
        self._drain_steers()

        # 1-3: format → call → parse, with Phase-8 retry on length
        # truncation (max-tokens hit). Truncated tool calls get one
        # silent retry; truncated text gets up to 3 continuation
        # nudges. ``_one_model_step_with_length_retry`` returns the
        # final assistant message after the retry chain settles.
        assistant_msg = self._one_model_step_with_length_retry()

        # The post-tool nudge (below) is synthetic — once the model
        # has seen it, take it back off the history so the visible
        # transcript carries only real turns.
        self._discard_pending_nudge()

        if self._interrupt_event.is_set():
            self.last_halt_reason = "interrupted"
            return self._halt_turn()

        # 4: append. The model can hold both text and tool_calls in
        # the same message (e.g. "I'll check that — call X"), so we
        # always append before deciding next steps.
        tool_calls = assistant_msg.get("tool_calls") or []
        final_text = assistant_msg.get("content") or ""
        if not tool_calls and not final_text.strip():
            # Reasoning budget exhausted: the model spent its whole
            # output allowance inside <think> and never surfaced an
            # answer. Deterministic provider/model limit — nudging
            # or retrying produces the same outcome, so surface it
            # plainly instead (Hermes thinking-exhaustion pattern).
            if assistant_msg.get("finish_reason") == "thinking_exhausted":
                note = (
                    "[the model spent its entire output budget "
                    "thinking and never reached an answer — ask "
                    "more narrowly, or raise model.max_tokens]"
                )
                exhausted = {**assistant_msg, "content": note}
                self._append_message(exhausted)
                self.callbacks.on_step(iteration, exhausted)
                self.last_halt_reason = "thinking_exhausted"
                return note
            # A genuinely empty response (whitespace text, no
            # calls). Right after a tool batch this is the classic
            # weak-local-model stall — one synthetic nudge usually
            # unsticks it (Hermes pattern). Only once per turn.
            prev = self._turn_messages[-1] if self._turn_messages else None
            if (
                not self._post_tool_nudge_used
                and prev is not None
                and prev.get("role") == "tool"
            ):
                self._post_tool_nudge_used = True
                self._nudge_pending = True
                self._pending_nudge_text = self._POST_TOOL_NUDGE
                self._append_message({
                    "role": "user", "content": self._POST_TOOL_NUDGE,
                })
                self.callbacks.on_thinking(
                    "[empty response after tool results — nudging once]"
                )
                continue
            # No nudge available: an empty assistant message poisons
            # the transcript — Anthropic rejects empty text blocks
            # on every later call — so store a placeholder while
            # returning "" to the caller (nothing speakable
            # happened).
            assistant_msg = {**assistant_msg, "content": "[empty response]"}
            self._append_message(assistant_msg)
            self.callbacks.on_step(iteration, assistant_msg)
            self.last_halt_reason = "empty_response"
            return ""
        self._append_message(assistant_msg)
        self.callbacks.on_step(iteration, assistant_msg)

        if not tool_calls:
            # 5: candidate final answer. Station-2 verify gate first
            # (see loop/verify_gate.py): catch a narrated PLAN with no
            # call, or a claimed action no tool performed, with at most
            # ONE soft nudge per turn. If the model still answers the
            # same way after the nudge, its answer stands — the gate
            # informs, it never denies.
            # Then the convergence finish checks (untested code edit,
            # a named file never made) — each also at most once.
            if verify_gate.gate_enabled():
                names = {getattr(t, "name", "") for t in (self._all_tools or [])}
                nudge = None if self._verify_nudge_used else verify_gate.verify_final(
                    final_text,
                    self._turn_tool_successes,
                    names,
                    user_prompt=user_message,
                )
                self._verify_nudge_used |= nudge is not None
                nudge = nudge or self._convergence.finish_nudge(names)
                if nudge is not None:
                    self._nudge_pending = True
                    self._pending_nudge_text = nudge
                    self._append_message({"role": "user", "content": nudge})
                    self.callbacks.on_thinking(
                        "[verify gate: answer not backed by action — "
                        "nudging once]"
                    )
                    continue
            return self._apply_mutation_footer(final_text)

        # 5-gesture: the model spoke and only moved its body. A tool
        # registered with side_effect="gesture" has a result that needs
        # no words, so those words are the reply — another model call
        # only repeats or pads them (measured on Gemma 4 E4B). The
        # result stays in the history, so a refused move is seen on
        # the next turn. A chained request keeps the full loop.
        if (
            final_text.strip()
            and all(
                getattr(self._dispatch_by_name.get(tc.get("name") or ""),
                        "side_effect", "") == "gesture"
                for tc in tool_calls
            )
            and not _looks_multistep(user_message)
        ):
            for tc in tool_calls:
                tool_calls_made += 1
                self._dispatch_one_tool(tc)
            return self._apply_mutation_footer(final_text)

        # 5a: skip-final short-circuit. When the FIRST iteration
        # returns exactly one tool call to a deterministic tool, the
        # finalizer phrases the result and we return without a
        # second model call. Subsequent iterations don't qualify —
        # by then the model is mid-conversation and needs the full
        # loop.
        #
        # Additionally suppress skip-final when the user message
        # has multi-step intent ("and then", "first … then",
        # numbered lists, etc.) — those tasks legitimately need
        # the full loop even if the model's *first* call happens
        # to be a deterministic skip-final tool. Without this
        # check, "what's the time, then look up the weather" was
        # finalising on ``get_time`` and silently dropping the
        # weather step.
        if (
            iteration == 1
            and len(tool_calls) == 1
            and tool_calls[0].get("name", "") in self.skip_final_tools
            and not _looks_multistep(user_message)
        ):
            tc = tool_calls[0]
            tool_calls_made += 1
            self._dispatch_one_tool(tc)
            # The result lives on the just-appended tool message.
            tool_msg = self.messages[-1]
            return self._finalize_skip_final(
                tc.get("name") or "",
                tool_msg.get("content"),
                user_message,
            )

        # 6: dispatch every tool call, append each result. Identical
        # READ calls within the same batch dedupe to one dispatch —
        # models occasionally emit the same read twice in one
        # message; recomputing wastes a call and re-bloats context.
        # Write-side duplicates dispatch as asked (a double ``speak``
        # may be intentional).
        #
        # 6a: ALL-READ batches (>1 call, every tool explicitly
        # ``side_effect="read"``, none interactive) execute
        # CONCURRENTLY — wall-clock becomes the slowest call
        # instead of the sum (Hermes tool_executor pattern, gated
        # to the provably safe subset). Anything else stays
        # sequential.
        if self._batch_is_parallel_safe(tool_calls):
            tool_calls_made += len(tool_calls)
            self._dispatch_parallel(tool_calls)
            if self._interrupt_event.is_set():
                self.last_halt_reason = "interrupted"
                return self._halt_turn()
            halt = loop_halt_reason(
                0 if self._turn_budget else tool_calls_made,
                self._call_signature_counts,
                self._failure_signature_counts,
            ) or self._convergence.halt_reason()
            if halt:
                self.last_halt_reason = halt
                return self._halt_turn()
            continue

        seen_in_batch: dict[str, str] = {}
        for tc in tool_calls:
            tool_calls_made += 1
            if self._interrupt_event.is_set():
                self.last_halt_reason = "interrupted"
                return self._halt_turn()

            dup_sig = call_signature(
                tc.get("name") or "", tc.get("arguments") or {},
            )
            tdef = self._dispatch_by_name.get(tc.get("name") or "")
            if (
                tdef is not None
                and getattr(tdef, "side_effect", "") == "read"
                and dup_sig in seen_in_batch
            ):
                self._append_message({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or "",
                    "name": tc.get("name") or "",
                    "content": _stringify({
                        "ok": True,
                        "duplicate_of": seen_in_batch[dup_sig],
                        "note": (
                            "identical call deduplicated this "
                            "iteration — see that result"
                        ),
                    }),
                })
                continue
            seen_in_batch[dup_sig] = tc.get("id") or "(first)"

            self._dispatch_one_tool(tc)

            # Backstop check after each call — catches the model
            # that hammers the same (tool, args) before its next
            # response. The reason string is human-readable so the
            # TUI / log row can surface it unchanged.
            halt = loop_halt_reason(
                0 if self._turn_budget else tool_calls_made,
                self._call_signature_counts,
                self._failure_signature_counts,
            ) or self._convergence.halt_reason()
            if halt:
                self.last_halt_reason = halt
                return self._halt_turn()

        # 6b-performance: every call moved the body and one was a
        # performance (side_effect="performance": what the tool does
        # IS the reply, e.g. a scene the host then performs). Once it
        # is taken, the turn ends on the words that came with the
        # call, even none, chained request or not: another model call
        # only narrates what is about to be seen. A refused one stays
        # in the loop, so the model reads why and tries again.
        if self._performed(tool_calls):
            return self._apply_mutation_footer(final_text)

    # Fell out of the for-loop: max_iterations exhausted with the
    # model still trying to use tools. Spend ONE toolless grace
    # call asking the model to wrap up — a spoken summary of what
    # happened beats "[halted: hit max_iterations]" every time.
    if self.last_halt_reason is None:
        self.last_halt_reason = (
            f"hit max_iterations={self.max_iterations} without a final answer"
        )
        return self._wind_down_summary()
    return self._halt_turn()


def _performed(self, tool_calls: list) -> bool:
    """Whether this batch was gestures plus at least one performance,
    and every performance was taken (its result does not say
    ``ok: false``)."""
    kinds = {tc.get("id") or "": getattr(
        self._dispatch_by_name.get(tc.get("name") or ""), "side_effect", "")
        for tc in tool_calls}
    if "performance" not in kinds.values() or not set(kinds.values()) <= {"gesture", "performance"}:
        return False
    import json
    for msg in self._turn_messages[-len(tool_calls):]:
        if msg.get("role") != "tool" or kinds.get(msg.get("tool_call_id") or "") != "performance":
            continue
        try:
            result = json.loads(msg.get("content") or "")
        except ValueError:
            return False
        if not isinstance(result, dict) or result.get("ok") is False or "error" in result:
            return False
    return True


def _finalize_skip_final(
    self,
    tool_name: str,
    tool_result: Any,
    user_message: str,
) -> str:
    """Call the skip-final finalizer to phrase the tool result and
    append a synthetic assistant message for history continuity.

    Doing the append here (rather than letting the finalizer mutate
    the message list) means the next turn sees a clean
    user → assistant(tool_call) → tool → assistant transcript, even
    though the second assistant text was produced by the finalizer
    path instead of the main model loop.
    """
    self.last_skip_final = True
    try:
        answer = self.skip_final_finalizer(
            tool_name, tool_result, user_message,
        )
    except Exception as exc:  # noqa: BLE001 — finaliser bugs degrade gracefully
        answer = (
            f"[skip-final finalizer failed: {type(exc).__name__}; "
            f"raw result: {tool_result}]"
        )
    self._append_message({"role": "assistant", "content": answer})
    self.callbacks.on_step(self.last_iteration_count + 1, self.messages[-1])
    return answer


def _final_text_or_halt(self) -> str:
    """Return the most recent assistant text FROM THIS TURN, falling
    back to the halt reason when no text exists. Scanning all of
    ``self.messages`` here re-surfaced the PREVIOUS turn's answer
    when a turn was interrupted before its first model response —
    the voice loop would then speak the old answer again."""
    for msg in reversed(self._turn_messages):
        if msg.get("role") == "assistant" and msg.get("content"):
            return msg["content"]  # type: ignore[return-value]
    return f"[halted: {self.last_halt_reason or 'no response'}]"
