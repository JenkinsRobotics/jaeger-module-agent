"""``JaegerAgent`` — the agent loop, framework-free.

The ``format → call → parse → dispatch`` loop is implemented by the
turn, inference, dispatch and transcript modules. This facade owns state. ``run_turn`` drives one user message to a final assistant text,
dispatching tool calls along the way through the registered ``ToolDef``
contracts. The adapter owns wire-format translation and the actual model
call; the agent owns the loop, the budget, the cancel flag, the halt
backstop, and the observability hooks.

The agent is *stateful per turn*: ``self.messages`` is the running
conversation, ``self._interrupt_event`` is the cancel signal, and the
two signature-count dicts are the loop backstops. The runtime owns one loop per conversation. The desktop primary queue
serializes foreground and scheduled turns; bounded helpers use subordinate
loops with restricted tools and the same serialized model adapter.
"""

from __future__ import annotations

import threading
from typing import Any

from typing import Callable

from jaeger_agent.adapters.base import ProviderAdapter
from jaeger_agent.core.cancellation import bind_turn_cancellation
from jaeger_agent.loop.callbacks import AgentCallbacks
from jaeger_agent.loop.convergence import TurnConvergence
from jaeger_agent.schemas.message_types import Message, ToolCall
from jaeger_os.core.tools.tool_registry import get_tools
from jaeger_os.core.tools.tool_schema import ToolDef
from jaeger_agent.util.context_guard import ContextGuard


from . import turn, transcript, inference, dispatch
from .support import _exclude_beta as _exclude_beta, _MULTISTEP_PATTERNS as _MULTISTEP_PATTERNS, _MULTISTEP_RE as _MULTISTEP_RE, _looks_multistep as _looks_multistep, _stringify as _stringify, _merge_guidance as _merge_guidance, _MUTATION_TOOLS as _MUTATION_TOOLS, _OVERFLOW_HINTS as _OVERFLOW_HINTS, _looks_like_overflow as _looks_like_overflow, _SURROGATE_RE as _SURROGATE_RE, _scrub_surrogates_in_messages as _scrub_surrogates_in_messages, _classify_adapter_error as _classify_adapter_error, _retry_delay as _retry_delay, _hash_result as _hash_result, _default_skip_final_finalizer as _default_skip_final_finalizer

# Type alias for the skip-final finalizer. Takes the tool name, the
# tool result, and the user message that triggered the turn; returns
# the final assistant text. The default formatter does a one-line JSON
# dump — callers (eventually ``main.py``) install a bounded model call
# here so the answer reads as a natural sentence.
SkipFinalFinalizer = Callable[[str, "object", str], str]
ToolsetResolver = Callable[[set[str]], set[str]]
ToolVisibility = Callable[[str], bool]
TurnStartHook = Callable[[], None]


# ── module-owned defaults ────────────────────────────────────────────
#
# Resolved lazily, not imported at module scope: tool_bundles imports
# toolset_scoping, tools.files imports the workspace, and the loop is
# imported by all of them. Doing it at call time keeps that graph
# acyclic without anyone having to remember the order.
#
# Each returns None if its piece is unavailable, so a partial install
# degrades to "no scoping" rather than failing to construct an agent.


def _default_toolset_resolver() -> ToolsetResolver | None:
    try:
        from jaeger_agent.schemas.tool_bundles import resolve_toolsets
    except Exception:  # noqa: BLE001 — scoping is optional, an agent is not
        return None
    return resolve_toolsets


def _default_tool_visibility() -> ToolVisibility | None:
    try:
        from jaeger_agent.skill_registry.toolset_scoping import tool_visible
    except Exception:  # noqa: BLE001
        return None
    return tool_visible


def _default_turn_start_hook() -> TurnStartHook | None:
    """The per-turn file-read tracker — ONLY if the file tools are loaded.

    Deliberately reads ``sys.modules`` instead of importing. Importing
    ``jaeger_agent.tools.files`` runs the ``jaeger_agent.tools`` package
    ``__init__``, which registers all ~96 built-in tools as a side
    effect — so an earlier version of this function turned every
    ``JaegerAgent(...)`` into a fully armed agent whether the caller
    wanted tools or not. A chat demo with no tools blew its 4096-token
    window on a tool catalogue it never asked for.

    An app that wants the built-ins imports ``jaeger_agent.tools``; then
    this finds it and wires up. An app that doesn't gets a bare loop,
    which is what it asked for.
    """
    import sys

    module = sys.modules.get("jaeger_agent.tools.files")
    return getattr(module, "reset_read_tracker", None) if module else None



class JaegerAgent:
    """One agent — one adapter (with optional fallbacks), one
    conversation, one cancel flag. Build a fresh instance per logical
    context."""


    def __init__(
        self,
        adapter: ProviderAdapter,
        *,
        fallback_adapters: list[ProviderAdapter] | None = None,
        system_prompt: str = "",
        tools: list[ToolDef] | None = None,
        toolsets: set[str] | frozenset[str] | list[str] | None = None,
        max_iterations: int = 50,
        callbacks: AgentCallbacks | None = None,
        skip_final_tools: set[str] | frozenset[str] | None = None,
        skip_final_finalizer: SkipFinalFinalizer | None = None,
        context_guard: "ContextGuard | None" = None,
        toolset_resolver: ToolsetResolver | None = None,
        tool_visibility: ToolVisibility | None = None,
        turn_start_hook: TurnStartHook | None = None,
        turn_limits: Any = None,
    ) -> None:
        self.primary_adapter = adapter
        self.fallback_adapters: list[ProviderAdapter] = list(fallback_adapters or [])
        self.system_prompt = system_prompt
        # Tool selection precedence:
        #   1. explicit ``tools=`` list  — caller picks exact ToolDefs
        #   2. ``toolsets={...}`` set    — pick by category; resolve to names
        #   3. neither → every tool in the registry (legacy default)
        # Toolsets are the Hermes-style pattern that keeps per-turn
        # context tight: only the relevant ~10 tools land in the
        # model's schema, not all 80.
        # ``_all_tools`` holds the FULL registered set the agent can
        # dispatch + validate against. ``tools`` (the property below)
        # filters this per access through :func:`tool_visible` so a
        # mid-session ``load_tools`` call expands what the model sees
        # on the very next turn — without rebuilding the agent.
        # Beta gating: tools marked ``beta=True`` (still stabilising —
        # avatar / animation while Mochi is the testbed) are excluded
        # from the catalogue entirely unless dev mode is on, so a
        # half-tested tool can't break a daily-driver session. An
        # explicit ``tools=[...]`` list bypasses the gate — the caller
        # picked those ToolDefs deliberately.
        # These three used to be injected by a JaegerAI subclass, back
        # when the toolset bundles, the visibility gate and the per-turn
        # file tracker were all application code. 0.11 moved them into
        # this package, so the subclass was injecting the module into
        # itself — an embedder that skipped it silently lost toolset
        # scoping. They default to the module's own now; pass an
        # explicit value to override, or ``False`` to opt out entirely.
        self._toolset_resolver = (
            _default_toolset_resolver() if toolset_resolver is None else toolset_resolver
        )
        self._tool_visibility = (
            _default_tool_visibility() if tool_visibility is None else tool_visibility
        )
        self._turn_start_hook = (
            _default_turn_start_hook() if turn_start_hook is None else turn_start_hook
        )
        # Toolsets the prompt router opened for THIS conversation (see
        # skill_registry/toolset_routing.py); only grows, like load_tools.
        self._routed_toolsets: set[str] = set()
        for attr in ("_toolset_resolver", "_tool_visibility", "_turn_start_hook"):
            if getattr(self, attr) is False:
                setattr(self, attr, None)
        if tools is not None:
            self._all_tools: list[ToolDef] = list(tools)
            self._tools_filter_locked = True   # explicit list = caller knows best
        elif toolsets is not None:
            if self._toolset_resolver is None:
                raise ValueError(
                    "toolsets require a toolset_resolver supplied by the host application"
                )
            wanted = self._toolset_resolver(set(toolsets))
            self._all_tools = _exclude_beta(
                [t for t in get_tools() if t.name in wanted]
            )
            self._tools_filter_locked = False
        else:
            self._all_tools = _exclude_beta(get_tools())
            self._tools_filter_locked = False
        # Per-agent dispatch map. ``_dispatch_one_tool`` previously
        # resolved by name against the *global* registry — so an agent
        # built with ``tools=[a, b, c]`` (an explicit allowlist) would
        # still happily dispatch any other globally registered tool
        # the model named. Building the map from ``_all_tools`` here
        # binds dispatch to the agent's *intended* set.
        # The map is rebuilt at the top of every turn (see
        # ``_refresh_tool_catalog``) so tools registered mid-session
        # become dispatchable without rebuilding the agent.
        self._dispatch_by_name: dict[str, ToolDef] = {
            t.name: t for t in self._all_tools
        }
        # Record the originally-requested toolset names for diagnostics
        # (the ``/runtime`` panel surfaces this); not used by the loop.
        self.toolsets: frozenset[str] = frozenset(toolsets or ())
        self.max_iterations = int(max_iterations)
        self.turn_limits = turn_limits
        self._turn_budget = None
        self.callbacks = callbacks or AgentCallbacks()

        # Skip-final: tools whose dict result IS the answer (``get_time``,
        # ``recall``, ``calculate``, …). When the turn's first model
        # response is a single tool call to one of these, the loop
        # dispatches the tool, calls the finalizer to phrase the result,
        # and returns — bypassing the second model call entirely. Saves
        # 1-3 seconds per qualifying turn.
        self.skip_final_tools: frozenset[str] = frozenset(skip_final_tools or ())
        self.skip_final_finalizer: SkipFinalFinalizer = (
            skip_final_finalizer or _default_skip_final_finalizer
        )

        # Pre-flight context guardrail. The loop hands every prompt to
        # ``guard.trim_to_fit`` before formatting, so an overflow is
        # caught here rather than as a hard error from the server. A
        # None default disables the guard (legacy callers / tests).
        self.context_guard: ContextGuard | None = context_guard

        # Mid-turn steering (Hermes ``/steer`` pattern): user text that
        # arrives WHILE a turn is running queues here and is injected as
        # a real user message before the next model step — guidance
        # lands without killing the in-flight work. Survives across
        # turns: a steer that misses the last model step of one turn
        # delivers at the top of the next.
        self._steer_queue: list[str | tuple[str, Callable[[], None]]] = []
        self._steer_lock = threading.Lock()
        self._turn_active = False

        # Running state — fresh per agent, never reused across instances.
        self.messages: list[Message] = []
        # The Message objects appended during the CURRENT turn, in
        # order. Tracked by object (not index) because the context
        # guard can rebind ``self.messages`` to a head-trimmed copy
        # mid-turn — an index recorded at turn start goes stale the
        # moment that happens. ``runtime_bridge.drive_one_turn`` reads
        # ``last_turn_messages`` for the per-turn slice.
        self._turn_messages: list[Message] = []
        self._interrupt_event = threading.Event()

        # Loop-backstop counters. Reset at the start of every turn so a
        # spinning previous turn can't carry over and trip the new one.
        self._call_signature_counts: dict[str, int] = {}
        self._failure_signature_counts: dict[str, int] = {}
        # (tool, path) → first error line, for file mutations that
        # failed and were never superseded by a later success on the
        # same target. Drives the verifier footer on the final answer.
        self._failed_mutations: dict[tuple[str, str], str] = {}
        # Last result hash per call signature, for READ tools only.
        # Identical read calls whose results CHANGE are legitimate
        # polling (``check_background`` every few seconds) — only a
        # repeat with the SAME result counts toward the identical-call
        # halt. Write-side tools keep the strict pre-dispatch count.
        self._read_result_hashes: dict[str, str] = {}
        # Verify gate (station 2 — see loop/verify_gate.py): tool names
        # that SUCCEEDED this turn (feeds the claim-vs-action check) and
        # the once-per-turn nudge latch. ``_pending_nudge_text`` is
        # whichever synthetic nudge is currently in history awaiting
        # removal (post-tool or verify — they share the lifecycle).
        self._turn_tool_successes: set[str] = set()
        self._verify_nudge_used = False
        self._pending_nudge_text: str | None = None
        # Edit→run and requested-file tracking (loop/convergence.py).
        self._convergence = TurnConvergence()
        # Plan mode: read-only. Any tool not declared side_effect="read"
        # is refused with a pointer to present a plan instead. Off by
        # default; hosts flip it per agent at runtime.
        self.plan_mode = False

        # Diagnostic surface — populated by the most recent ``run_turn``.
        # ``last_halt_reason`` is None on a clean finish; a string when
        # the backstop or interrupt cut the loop short.
        self.last_halt_reason: str | None = None
        self.last_iteration_count: int = 0
        # Phase-8 liveness: wall-clock timestamp of the most recent
        # observed progress — set on every heartbeat tick during a
        # model call, and on every tool dispatch. The TUI / gateway
        # uses this for "still working?" checks.
        self.last_activity_ts: float = 0.0
        self.last_activity_desc: str = "idle"
        # ``True`` when the most recent turn short-circuited via
        # skip-final. The TUI / latency log uses this to colour the
        # status bar and distinguish fast-finalised turns from full
        # multi-iteration turns.
        self.last_skip_final: bool = False

        # Token usage accumulator — refreshed on every successful
        # adapter call within a turn. The bench reads
        # ``last_prompt_tokens`` + ``last_completion_tokens`` to
        # compute real tokens/sec (vs the whitespace-split estimate
        # in summarise()). Each adapter that exposes ``usage`` on
        # its raw response (OpenAI-shape, llama-cpp, Anthropic)
        # contributes; adapters without usage info just don't add to
        # the totals. Reset to 0 at the start of every ``run_turn``.
        self.last_prompt_tokens: int = 0
        self.last_completion_tokens: int = 0
        # Real time-to-first-token of the turn's FIRST model call (the
        # routing decision — the latency the operator feels in voice).
        # None when no adapter reported one.
        self.last_ttft_s: float | None = None


    @property
    def tools(self) -> list[ToolDef]:
        """The tools visible to the model THIS turn.

        Recomputed on every access so a mid-session ``load_tools``
        call (which mutates the shared visibility state in
        :mod:`jaeger_os.agent.skill_registry.toolset_scoping`) takes effect on the
        next turn without rebuilding the agent. The full set the agent
        can dispatch + validate against lives in ``self._all_tools`` —
        ``describe_tool`` reads from there so the model can peek at a
        hidden tool's schema without loading the whole category."""
        if self._tools_filter_locked:
            # Caller passed ``tools=[...]`` explicitly — honour it.
            visible = list(self._all_tools)
        elif self._tool_visibility is None:
            visible = list(self._all_tools)
        else:
            from jaeger_agent.skill_registry.toolset_scoping import TOOLSETS
            routed = set().union(*(TOOLSETS[ts] for ts in self._routed_toolsets))
            visible = [t for t in self._all_tools
                       if t.name in routed or self._tool_visibility(t.name)]

        # Final-output speech in a multimodal face is a typed response channel,
        # not an agent tool. Exclude both current and legacy spellings even from
        # an explicit tool list so no adapter can send those schemas to the
        # model while the self-contained engine owns output.
        try:
            from jaeger_agent.core.outputs import multimodal_output_active

            if multimodal_output_active():
                visible = [
                    tool
                    for tool in visible
                    if tool.name not in {"text_to_speech", "speak"}
                ]
        except Exception:  # noqa: BLE001 — tool presentation must stay safe
            pass
        return visible


    @property
    def all_tools(self) -> list[ToolDef]:
        """Every tool the agent can dispatch — including ones currently
        hidden from the model. Used by ``describe_tool`` + by the
        loop-backstop's "did you mean…?" suggestions."""
        return list(self._all_tools)


    @bind_turn_cancellation
    def run_turn(self, user_message: str, *, content: Any=None) -> str:
        return turn.run_turn(self, user_message, content=content)


    def _run_turn_inner(self, user_message: str) -> str:
        return turn._run_turn_inner(self, user_message)


    def _performed(self, tool_calls: list) -> bool:
        return turn._performed(self, tool_calls)


    def interrupt(self) -> None:
        """Signal the loop to bail at the next safe point. Idempotent —
        re-firing after the loop has already exited is a no-op. The next
        :meth:`run_turn` clears the event at the top so a stale signal
        can't kill the next turn."""
        self._interrupt_event.set()
        self.callbacks.on_interrupt()


    def steer(self, text: str, *, on_applied=None) -> bool:
        """Inject user guidance into the RUNNING turn without killing
        it. The text lands as a real user message before the next model
        step — "actually use metric units", "skip the third file" —
        steering the in-flight work instead of restarting it.

        Returns ``True`` when a turn is active and the steer was
        queued; ``False`` when no turn is running (the caller should
        deliver the text as an ordinary message instead). Thread-safe —
        this is called from the voice/TUI thread while ``run_turn``
        owns the worker thread."""
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        with self._steer_lock:
            if not self._turn_active:
                return False
            # Receipt-bearing hosts already hold a queued follow-up. Only its
            # actual insertion into this turn should consume that fallback.
            self._steer_queue.append((cleaned, on_applied) if on_applied else cleaned)
        self.touch_activity("steer queued")
        return True


    def _drain_steers(self) -> None:
        """Move queued steer texts into the conversation as user
        messages. Called at the top of every loop iteration, so a steer
        is seen by the very next model step."""
        with self._steer_lock:
            if not self._steer_queue:
                return
            items = list(self._steer_queue)
            self._steer_queue.clear()
        for item in items:
            text, receipt = item if isinstance(item, tuple) else (item, None)
            self._append_message({"role": "user", "content": text})
            if receipt:
                receipt()
            self.callbacks.on_thinking(
                f"[mid-turn steer injected: {text[:80]}]"
            )


    def reset_interrupt(self) -> None:
        """Clear the interrupt event manually. ``run_turn`` does this on
        entry too, so calling here is only needed by code that wants to
        unstick the event between turns without starting one."""
        self._interrupt_event.clear()


    @property
    def interrupted(self) -> bool:
        """True when an interrupt has been signalled and not yet cleared."""
        return self._interrupt_event.is_set()


    @property
    def interrupt_event(self) -> threading.Event:
        """Direct access to the underlying ``threading.Event`` — exposed
        so adapters can pass it into :func:`interruptible_call`."""
        return self._interrupt_event


    def describe(self) -> str:
        """One-line label for logs / status. Mirrors the existing
        ``_brain_line`` shape so the TUI status bar can use it unchanged
        when the migration lands."""
        return self.primary_adapter.describe()


    def tool_names(self) -> list[str]:
        """The tool surface this agent can see, in registration order.
        Useful for the ``/tools`` slash command and for skill-aware
        diagnostics."""
        return [t.name for t in self.tools]


    @property
    def last_turn_messages(self) -> list[Message]:
        """The ``Message`` objects produced by the most recent turn, in
        order (user message included). Stable across mid-turn context
        trims — callers must NOT slice ``self.messages`` by a length
        recorded at turn start, because the context guard rebinds the
        list to a head-trimmed copy when the prompt outgrows the
        window."""
        return list(self._turn_messages)


    def _append_message(self, msg: Message) -> None:
        return transcript._append_message(self, msg)


    def _pop_message(self) -> None:
        return transcript._pop_message(self)


    def _close_dangling_tool_calls(self, reason: str) -> None:
        return transcript._close_dangling_tool_calls(self, reason)


    def _apply_mutation_footer(self, text: str) -> str:
        return transcript._apply_mutation_footer(self, text)


    def _halt_turn(self) -> str:
        return transcript._halt_turn(self)


    def _discard_pending_nudge(self) -> None:
        return transcript._discard_pending_nudge(self)


    def _wind_down_summary(self) -> str:
        return transcript._wind_down_summary(self)


    def _refresh_tool_catalog(self) -> None:
        """Pick up tools registered AFTER this agent was built (skill
        installed / activated mid-session) so they become visible and
        dispatchable on the next turn. Honours the construction
        contract: an explicit ``tools=[...]`` allowlist never grows;
        a ``toolsets=`` agent re-resolves its categories; a default
        agent tracks the full registry. Beta tools stay excluded
        outside dev mode (re-checked per turn, so flipping
        ``JAEGER_DEV_MODE`` doesn't need an agent rebuild)."""
        if self._tools_filter_locked:
            return
        try:
            if self.toolsets:
                if self._toolset_resolver is None:
                    return
                wanted = self._toolset_resolver(set(self.toolsets))
                self._all_tools = _exclude_beta(
                    [t for t in get_tools() if t.name in wanted]
                )
            else:
                self._all_tools = _exclude_beta(get_tools())
            self._dispatch_by_name = {t.name: t for t in self._all_tools}
        except Exception:  # noqa: BLE001 — a registry hiccup must not kill the turn
            pass


    _MAX_LENGTH_CONTINUE_RETRIES = 3


    _MAX_TRUNCATED_TOOL_CALL_RETRIES = 1


    _LENGTH_CONTINUE_NUDGE = (
        "Your previous response was cut off because it hit the output "
        "token limit. Continue from exactly where you stopped — no "
        "preamble, no restatement, just the next characters."
    )


    _POST_TOOL_NUDGE = (
        "Your last response was empty. Read the tool results above and "
        "continue the task — produce your answer now, or make the next "
        "tool call if more work is needed."
    )


    _WIND_DOWN_PROMPT = (
        "You have reached the tool-call budget for this turn. Stop "
        "using tools now. In one short reply: summarise what you "
        "accomplished, what remains undone, and the single next step "
        "you would take."
    )


    def _one_model_step_with_length_retry(self) -> Message:
        return inference._one_model_step_with_length_retry(self)


    def _on_call_heartbeat(self, elapsed_s: float) -> None:
        return inference._on_call_heartbeat(self, elapsed_s)


    def touch_activity(self, desc: str) -> None:
        return inference.touch_activity(self, desc)


    def _accumulate_usage(self, raw: Any) -> int:
        return inference._accumulate_usage(self, raw)


    stale_call_timeout_s: float | None = 30.0


    _RATE_LIMIT_RETRIES = 2


    _TRANSIENT_RETRIES = 1


    def _one_model_step(self) -> Message:
        return inference._one_model_step(self)


    def _dispatch_one_tool(self, tc: ToolCall) -> None:
        return dispatch._dispatch_one_tool(self, tc)


    _PATH_SCOPED_READ = frozenset({"read_file"})


    _PATH_SCOPED_WRITE = frozenset({
        "write_file", "append_file", "edit_file", "patch", "delete_file"})


    _SERIAL_READ_TOOLS = frozenset({
        "recall", "list_facts", "search_memory", "session_search",
    })


    @staticmethod
    def _call_path(tc: ToolCall) -> str | None:
        return dispatch._call_path(tc)


    @staticmethod
    def _paths_overlap(a: str, b: str) -> bool:
        return dispatch._paths_overlap(a, b)


    def _batch_is_parallel_safe(self, tool_calls: list[ToolCall]) -> bool:
        return dispatch._batch_is_parallel_safe(self, tool_calls)


    def _dispatch_parallel(self, tool_calls: list[ToolCall]) -> None:
        return dispatch._dispatch_parallel(self, tool_calls)


    def _prepare_dispatch(self, tc: ToolCall) -> dict[str, Any]:
        return dispatch._prepare_dispatch(self, tc)


    def _execute_prepared(self, prep: dict[str, Any]) -> Any:
        return dispatch._execute_prepared(self, prep)


    def _finish_dispatch(self, prep: dict[str, Any], content: Any) -> None:
        return dispatch._finish_dispatch(self, prep, content)


    def _finalize_skip_final(self, tool_name: str, tool_result: Any, user_message: str) -> str:
        return turn._finalize_skip_final(self, tool_name, tool_result, user_message)


    def _final_text_or_halt(self) -> str:
        return turn._final_text_or_halt(self)


__all__ = ["JaegerAgent", "SkipFinalFinalizer", "ToolsetResolver", "ToolVisibility", "TurnStartHook"]
