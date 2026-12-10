"""Provider invocation, usage accounting and bounded retry/fallback policy.

Internal routines receive the existing agent explicitly. No mixin, global
agent or second runtime owns the turn. Public entry points remain on JaegerAgent.
"""
from __future__ import annotations
import time
from typing import Any
from jaeger_agent.dialects.recover import recover_tool_calls
from jaeger_agent.loop.interrupt import AgentInterrupted, StaleCallTimeout
from jaeger_agent.schemas.message_types import Message
from .support import _looks_like_overflow, _scrub_surrogates_in_messages, _classify_adapter_error, _retry_delay

def _one_model_step_with_length_retry(self) -> Message:
    """Wrap :meth:`_one_model_step` with Phase-8 length-retry logic.

    Two distinct cases:

      1. ``finish_reason == "length"`` AND the response has
         ``tool_calls`` → the call's JSON args were truncated.
         Retry the model call ONCE without appending the broken
         response. Two truncations in a row → return the partial
         so the loop can surface it as an error.

      2. ``finish_reason == "length"`` AND the response is plain
         text → the answer got cut off. Append the partial,
         inject a continuation nudge, retry. Concatenate text on
         each subsequent successful step. Up to 3 nudges; on
         exhaustion return the accumulated partial.

    Non-length finish reasons return the assistant message
    unchanged.
    """
    # Case 1: truncated tool call.
    for _ in range(self._MAX_TRUNCATED_TOOL_CALL_RETRIES + 1):
        msg = self._one_model_step()
        if (
            msg.get("finish_reason") == "length"
            and msg.get("tool_calls")
        ) or msg.get("finish_reason") == "tool_call_cut":
            # Don't append the broken call to history — retry the
            # same model step with the same input. One retry only.
            # ("tool_call_cut": the adapter found a call that never
            # closed, and has already taken it out of the words.)
            self.callbacks.on_thinking(
                "[truncated tool call detected — retrying once]"
            )
            continue
        break
    # If we exited the loop with a truncated tool call still on
    # the table, fall through to case 2's append-and-nudge — at
    # least the partial reaches the loop where the dispatcher
    # will surface a clean validation error.

    # Case 2: truncated text (no tool calls, or tool-call retry
    # exhausted). Append and nudge up to N times.
    retries = 0
    accumulated_text: list[str] = []
    while (
        msg.get("finish_reason") == "length"
        and not msg.get("tool_calls")
        and retries < self._MAX_LENGTH_CONTINUE_RETRIES
    ):
        partial = msg.get("content") or ""
        accumulated_text.append(partial)
        # Stash the partial as a real assistant message so the
        # next call sees it, then nudge as a user turn.
        self._append_message({"role": "assistant", "content": partial})
        self._append_message({
            "role": "user", "content": self._LENGTH_CONTINUE_NUDGE,
        })
        self.callbacks.on_thinking(
            f"[length-truncated response — continuation retry "
            f"{retries + 1}/{self._MAX_LENGTH_CONTINUE_RETRIES}]"
        )
        retries += 1
        try:
            msg = self._one_model_step()
        finally:
            # Trim the synthetic nudge turns back off the history
            # so the visible transcript only carries the final
            # stitched message — the nudges aren't user-authored
            # content. In a ``finally`` so an adapter exception
            # can't leave the synthetic turns stuck in history.
            self._pop_message()  # the nudge user turn
            self._pop_message()  # the partial assistant turn

    if accumulated_text:
        stitched = "".join(accumulated_text) + (msg.get("content") or "")
        msg = {**msg, "content": stitched}
    return msg


def _on_call_heartbeat(self, elapsed_s: float) -> None:
    """Adapter call heartbeat — updates the activity timestamp and
    forwards to the user-supplied callback. Fires every ~100 ms
    while a model call is in flight."""
    self.last_activity_ts = time.time()
    self.last_activity_desc = f"waiting on model ({elapsed_s:.1f}s)"
    self.callbacks.on_heartbeat(elapsed_s)


def touch_activity(self, desc: str) -> None:
    """Mark progress with a human-readable description. Use from
    tool implementations or callbacks to flag "still working" to
    the watchdog. Mirrors Hermes' ``_touch_activity``."""
    self.last_activity_ts = time.time()
    self.last_activity_desc = desc


def _accumulate_usage(self, raw: Any) -> int:
    """Extract token usage from an adapter's raw response and add
    to the per-turn counters. Returns THIS call's prompt-token
    count (0 when unavailable) so the context guard can calibrate
    its estimator from real usage. Best-effort: adapters that
    don't report usage just contribute zero. Known shapes:

      * OpenAI / llama-cpp:
          ``raw["usage"] = {"prompt_tokens": N, "completion_tokens": N}``
      * Anthropic (typed object or dict):
          ``usage = {"input_tokens": N, "output_tokens": N,
                     "cache_read_input_tokens": N,
                     "cache_creation_input_tokens": N}``

    Anthropic reports CACHED prompt tokens separately from
    ``input_tokens`` — ignoring them undercounted the real prompt
    size by whatever the cache served, which skewed both the cost
    telemetry and the guard calibration.

    Never raises — token-counting is observability, not control
    flow, so a malformed response must not break the turn.
    """
    usage: Any = None
    if isinstance(raw, dict):
        usage = raw.get("usage")
    else:
        usage = getattr(raw, "usage", None)
    if usage is None:
        return 0

    def _get(key: str) -> Any:
        if isinstance(usage, dict):
            return usage.get(key)
        return getattr(usage, key, None)

    # OpenAI / llama-cpp style.
    p = _get("prompt_tokens")
    c = _get("completion_tokens")
    # Anthropic style — input_tokens EXCLUDES cache reads/writes;
    # fold them back in so the count reflects the full prompt.
    if p is None:
        p = _get("input_tokens")
        for cache_key in (
            "cache_read_input_tokens", "cache_creation_input_tokens",
        ):
            extra = _get(cache_key)
            try:
                if p is not None and extra:
                    p = int(p) + int(extra)
            except (TypeError, ValueError):
                pass
    if c is None:
        c = _get("output_tokens")
    per_call_prompt = 0
    try:
        if p is not None:
            per_call_prompt = int(p)
            self.last_prompt_tokens += per_call_prompt
        if c is not None:
            self.last_completion_tokens += int(c)
    except (TypeError, ValueError):
        return 0
    return per_call_prompt


def _recover_text_calls(self, msg: Message) -> Message:
    """Promote a plain-text tool call the adapter's dialects missed, when
    it names a registered tool (see :mod:`jaeger_agent.dialects.recover`)."""
    text = msg.get("content")
    if msg.get("tool_calls") or not isinstance(text, str) or msg.get("finish_reason") == "tool_call_cut":
        return msg
    calls, rest = recover_tool_calls(text, frozenset(self._dispatch_by_name))
    if calls:
        msg = {**msg, "tool_calls": calls, "content": rest or None}
    return msg


def _one_model_step(self) -> Message:
    """Format → call → parse, with classified retry + adapter
    fallback.

    The primary adapter is tried first. A raised exception is
    classified (``cloud_errors.classify_exception``): RATE_LIMIT
    and TRANSIENT retry the SAME adapter with jittered backoff
    (the previous behaviour — any exception → next adapter — turned
    a 2-second 429 blip into a provider switch); AUTH / NOT_FOUND /
    UNKNOWN move straight to the next adapter. Backoff sleeps wait
    on the interrupt event, so a barge-in cuts the wait short.
    ``AgentInterrupted`` short-circuits the chain — that's the
    operator cancelling, not a backend failure. ``StaleCallTimeout``
    moves to the next adapter without retry — the stale window was
    already burned once.
    """
    adapters = [self.primary_adapter, *self.fallback_adapters]

    def _pre_flight_trim() -> None:
        # Pre-flight context guard. Prune/digest/drop history until
        # the prompt fits the ctx window; if even max compaction
        # can't fit, the guard raises ``ContextOverflow`` and we
        # surface that to the caller without hitting the model.
        # Called once up front AND again after a reactive
        # ``tighten()`` so the retry actually sends a smaller
        # prompt.
        if self.context_guard is None:
            return
        # Rewriting old tool results changes the prompt prefix and
        # throws away llama.cpp's prompt cache, so only prune once the
        # prompt is past 65% of the window and the room is needed.
        guard = self.context_guard
        if guard.budget.prune_stale_results and guard.estimate_messages_tokens(
            self.messages, system_prompt=self.system_prompt, tools=self.tools,
        ) >= 0.65 * guard.budget.ctx_window:
            self.messages = guard.prune_stale_results(self.messages)
        trim = self.context_guard.trim_to_fit(
            self.messages,
            system_prompt=self.system_prompt,
            tools=self.tools,
        )
        if (
            trim.dropped_count > 0
            or trim.pruned_count > 0
            or trim.inflight_pruned_count > 0
        ):
            detail = (
                f"[context-guard] pruned {trim.pruned_count} tool "
                f"result(s), dropped {trim.dropped_count} old "
                f"message(s) to fit ctx budget"
            )
            if trim.inflight_pruned_count > 0:
                # Worth calling out separately: this turn's own
                # results were compacted, so the model is now
                # working from stubs + artifact paths for those.
                detail += (
                    f"; compacted {trim.inflight_pruned_count} result(s) "
                    "from the current turn (full payloads remain on disk)"
                )
            self.callbacks.on_thinking(detail)
            self.messages = trim.messages

    _pre_flight_trim()

    # Scrub lone surrogates before the wire sees the transcript —
    # one poisoned paste otherwise crashes json.dumps in the SDK on
    # every later call.
    _scrub_surrogates_in_messages(self.messages)

    last_exc: Exception | None = None
    # One reactive-compaction retry per model step: when a SERVER
    # rejects the prompt as too large (our estimator was too
    # optimistic), tighten the estimator and retry — re-running the
    # pre-flight trim with pessimistic numbers drops more history.
    # Walking the fallback chain with the same oversized prompt is
    # pointless; tightening fixes the actual cause.
    overflow_tightened = False
    for adapter in adapters:
        attempt = 0
        while True:
            try:
                formatted = adapter.format_messages(
                    self.messages, self.tools, self.system_prompt,
                )
                raw = adapter.call(
                    formatted,
                    self._interrupt_event,
                    stale_timeout=self.stale_call_timeout_s,
                    on_heartbeat=self._on_call_heartbeat,
                    # Token-level deltas for live consumers (TTS
                    # sentence-chunking, TUI streaming). None when
                    # nobody is listening so adapters skip the
                    # per-chunk callback cost entirely.
                    on_delta=(
                        self.callbacks.on_stream_delta
                        if self.callbacks.stream_delta is not None
                        else None
                    ),
                )
                if self.last_ttft_s is None:
                    adapter_ttft = getattr(adapter, "last_ttft_s", None)
                    if adapter_ttft:
                        self.last_ttft_s = float(adapter_ttft)
                per_call_prompt = self._accumulate_usage(raw)
                if self.context_guard is not None and per_call_prompt:
                    try:
                        self.context_guard.observed_call(
                            per_call_prompt,
                            self.messages,
                            system_prompt=self.system_prompt,
                            tools=self.tools,
                        )
                    except Exception:  # noqa: BLE001 — calibration is best-effort
                        pass
                return _recover_text_calls(self, adapter.parse_response(raw))
            except AgentInterrupted:
                # Interrupt propagates — handled by ``run_turn`` via
                # the event check at the top of the next iteration.
                # Set the halt reason here so observers (TUI status,
                # latency log, voice loop's "cancel actually took
                # effect" check) can distinguish a user cancel from a
                # clean finish even though run_turn returns whatever
                # text was assembled.
                self._interrupt_event.set()
                self.last_halt_reason = "interrupted"
                return {"role": "assistant", "content": None}
            except StaleCallTimeout as exc:
                # Model stalled past the no-progress budget. For
                # in-process backends the abort flag has already
                # stopped the decode and reset the context (see
                # LocalLlamaAdapter.call); an HTTP fallback (if
                # configured) picks up next. If this was the last
                # adapter, the caller sees a clean ``stalled`` halt
                # reason rather than a generic exception.
                last_exc = exc
                self.last_halt_reason = "stalled"
                self.callbacks.on_thinking(
                    f"[adapter {adapter.describe()} stalled after "
                    f"{self.stale_call_timeout_s:.0f}s; "
                    f"try ``jaeger kill`` from another terminal "
                    f"if the TUI feels stuck]"
                )
                break  # next adapter — the stale window was burned
            except Exception as exc:  # noqa: BLE001 — adapter chain absorbs
                last_exc = exc
                if (
                    not overflow_tightened
                    and self.context_guard is not None
                    and _looks_like_overflow(exc)
                ):
                    overflow_tightened = True
                    self.context_guard.tighten()
                    self.callbacks.on_thinking(
                        "[server rejected the prompt as too large — "
                        "tightening the context estimator and "
                        "re-trimming]"
                    )
                    _pre_flight_trim()
                    continue  # same adapter, freshly trimmed prompt
                kind = _classify_adapter_error(exc)
                cap = {
                    "rate_limit": self._RATE_LIMIT_RETRIES,
                    "transient": self._TRANSIENT_RETRIES,
                }.get(kind, 0)
                if attempt < cap and not self._interrupt_event.is_set():
                    attempt += 1
                    delay = _retry_delay(kind, attempt, exc)
                    self.callbacks.on_thinking(
                        f"[adapter {adapter.describe()} "
                        f"{kind.lower().replace('_', ' ')} — retry "
                        f"{attempt}/{cap} in {delay:.1f}s]"
                    )
                    # Wait ON the interrupt event so a barge-in cuts
                    # the backoff short instead of sleeping through.
                    if self._interrupt_event.wait(delay):
                        self.last_halt_reason = "interrupted"
                        return {"role": "assistant", "content": None}
                    continue
                self.callbacks.on_thinking(
                    f"[adapter {adapter.describe()} failed: "
                    f"{type(exc).__name__} ({kind.lower()})]"
                )
                break  # next adapter
    # Every adapter raised — surface the last exception so the
    # caller (REPL, daemon) can decide what to do.
    assert last_exc is not None
    raise last_exc
