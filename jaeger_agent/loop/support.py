"""Small pure policies for turn classification and tool-result formatting."""
from __future__ import annotations
import re as _re
from typing import Any
from jaeger_agent.schemas.message_types import Message
from jaeger_os.core.tools.tool_schema import ToolDef, dev_mode_enabled

def _exclude_beta(tools: list[ToolDef]) -> list[ToolDef]:
    """Drop ``beta=True`` tools unless dev mode is on. The single
    chokepoint for the beta gate — both the constructor and the
    per-turn catalogue refresh route through here, so a beta tool is
    neither visible to the model nor dispatchable outside dev mode."""
    if dev_mode_enabled():
        return tools
    return [t for t in tools if not t.beta]


_MULTISTEP_PATTERNS = (
    " and then ", " then ", " after that", " next, ",
    " followed by ", " ; ",
    "step 1", "step 2", "step 3",
    "first,", "first ,", "second,", "third,",
    "finally,",
)


_MULTISTEP_RE = None  # built lazily


def _looks_multistep(user_message: str) -> bool:
    """Heuristic: does the user's message ask for more than one
    deliberate action?

    Used to suppress :attr:`JaegerAgent.skip_final_tools` short-circuit
    on prompts like *"what's the time, then look up the weather"*. The
    skip-final path can drop subsequent steps because it ends the turn
    after the first deterministic tool call — fine for one-shot
    questions, wrong for chained tasks.

    Conservative on purpose: a false POSITIVE (declaring single-step
    work multi-step) just falls back to the full loop — one extra
    model call. A false NEGATIVE silently drops user work. So we err
    toward calling it multi-step when in doubt.
    """
    if not user_message:
        return False
    text = " " + user_message.strip().lower() + " "
    if any(p in text for p in _MULTISTEP_PATTERNS):
        return True
    # Numbered list — "1. … 2. …" — also signals multi-step.
    import re
    if re.search(r"\b1[.)]\s.+\b2[.)]\s", text):
        return True
    return False


def _stringify(content: Any) -> str:
    """Tool results are arbitrary JSON-friendly Python. The internal
    message log stores them as strings so adapters don't have to
    re-encode on every format pass. ``json.dumps`` with ``default=str``
    handles non-serialisable objects without raising."""
    if content is None:
        return ""
    try:
        import json
        return json.dumps(content, default=str, ensure_ascii=False)
    except Exception:  # noqa: BLE001 — last-resort fallback
        return str(content)


def _merge_guidance(content: Any, guidance: str) -> Any:
    """Attach guardrail guidance to a tool result without losing the
    original payload. Dict gains a ``loop_guard`` key; string appends
    the guidance; anything else is wrapped. A second merge on the same
    dict concatenates rather than overwriting, so the pre-dispatch
    hook's guidance and the backstop warning can coexist."""
    if isinstance(content, dict):
        existing = content.get("loop_guard")
        merged = f"{existing}\n\n{guidance}" if existing else guidance
        return {**content, "loop_guard": merged}
    if isinstance(content, str):
        return f"{content}\n\n{guidance}"
    return {"result": content, "loop_guard": guidance}


_MUTATION_TOOLS = frozenset({
    "write_file", "patch", "append_file", "delete_file",
})


_OVERFLOW_HINTS = (
    "context window", "context length", "maximum context",
    "tokens to keep", "input is too long", "too many tokens",
    "exceeds the maximum",
)


def _looks_like_overflow(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(h in text for h in _OVERFLOW_HINTS)


_SURROGATE_RE = _re.compile(r"[\ud800-\udfff]")


def _scrub_surrogates_in_messages(messages: list[Message]) -> None:
    """Replace lone surrogates across every string the wire can carry —
    content, tool names, stringified args. In-place: once scrubbed, the
    history stays clean."""
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str) and _SURROGATE_RE.search(content):
            msg["content"] = _SURROGATE_RE.sub("�", content)
        for tc in (msg.get("tool_calls") or []):
            name = tc.get("name")
            if isinstance(name, str) and _SURROGATE_RE.search(name):
                tc["name"] = _SURROGATE_RE.sub("�", name)
            args = tc.get("arguments")
            if isinstance(args, dict):
                for k, v in list(args.items()):
                    if isinstance(v, str) and _SURROGATE_RE.search(v):
                        args[k] = _SURROGATE_RE.sub("�", v)
            elif isinstance(args, str) and _SURROGATE_RE.search(args):
                tc["arguments"] = _SURROGATE_RE.sub("�", args)


def _classify_adapter_error(exc: BaseException) -> str:
    """Classify an adapter exception for the retry policy. Delegates to
    :mod:`jaeger_os.core.runtime.cloud_errors` (HTTP status + class-name
    heuristics); degrades to ``UNKNOWN`` if the classifier itself is
    unavailable or chokes — UNKNOWN means "no retry, next adapter",
    which is the pre-classification behaviour."""
    try:
        from jaeger_agent.core.errors import classify_exception
        return classify_exception(exc)
    except Exception:  # noqa: BLE001 — classification must never mask the error
        return "unknown"


def _retry_delay(kind: str, attempt: int, exc: BaseException | None = None) -> float:
    """Jittered backoff sized for a VOICE agent — long waits are dead
    air, so the caps are far below Hermes' server-side defaults. Rate
    limits get room to clear (~2-8s); transient blips retry almost
    immediately (~1-2s). When the provider said how long to wait
    (Retry-After), that wins, capped at 30s: retrying sooner is refused."""
    from jaeger_agent.util.retry_utils import jittered_backoff
    if exc is not None:
        from jaeger_agent.core.retry_after import retry_after_seconds
        asked = retry_after_seconds(exc)
        if asked is not None:
            return asked
    if kind == "rate_limit":
        return jittered_backoff(attempt, base_delay=2.0, max_delay=8.0)
    return jittered_backoff(attempt, base_delay=1.0, max_delay=3.0)


def _hash_result(content: Any) -> str:
    """Stable hash of a tool result for the read-tool no-progress
    check. JSON-canonicalised when possible so dict key order doesn't
    fake progress."""
    import hashlib
    try:
        import json
        canonical = json.dumps(
            content, sort_keys=True, default=str, ensure_ascii=False,
        )
    except Exception:  # noqa: BLE001
        canonical = str(content)
    return hashlib.sha256(canonical.encode("utf-8", "replace")).hexdigest()


def _default_skip_final_finalizer(
    tool_name: str, tool_result: Any, user_message: str,
) -> str:
    """Default phrasing for skip-final: the result rendered as-is.

    The real-world caller (``main.py``) installs a finalizer that does
    a bounded model call (``max_tokens=120, temp=0.2``) to phrase the
    result conversationally. Unit tests use this default so the loop
    is testable without a model.
    """
    if isinstance(tool_result, str):
        return tool_result
    return _stringify(tool_result)
