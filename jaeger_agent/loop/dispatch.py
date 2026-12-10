"""Tool admission, execution and result recording. Parallelism never expands authority.

Internal routines receive the existing agent explicitly. No mixin, global
agent or second runtime owns the turn. Public entry points remain on JaegerAgent.
"""
from __future__ import annotations
from contextvars import copy_context
import time
import uuid
from typing import Any
from jaeger_agent.loop.loop_backstop import (
    call_signature,
    loop_warning,
    semantic_failure_signature,
)
from jaeger_agent.loop.arg_repair import missing_args_error, repair_tool_args, unknown_tool_error
from jaeger_agent.schemas.message_types import ToolCall
from jaeger_agent.util.untrusted_result import is_untrusted_tool, protect_tool_result
from .support import _stringify, _merge_guidance, _MUTATION_TOOLS, _hash_result

# Catalog lookups carry no side_effect tag but change nothing; plan mode
# would otherwise hide the tools the model needs to plan with.
_PLAN_MODE_ALLOWED = frozenset({"describe_tool", "list_tools", "load_tools"})


def _dispatch_one_tool(self, tc: ToolCall) -> None:
    """Validate, dispatch, append result. Captures both validation
    failures (Pydantic) and tool-raised exceptions as tool-result
    messages so the model can self-correct on the next turn rather
    than crashing the whole loop.

    Split into prepare → execute → finish so the parallel path
    (:meth:`_dispatch_parallel`) can run EXECUTE concurrently for
    all-read batches while prepare and finish stay serial and
    ordered (callbacks, backstop counters, and appends are not
    thread-safe and must observe batch order).
    """
    prep = self._prepare_dispatch(tc)
    content = self._execute_prepared(prep)
    self._finish_dispatch(prep, content)


def _call_path(tc: ToolCall) -> str | None:
    args = tc.get("arguments") or {}
    p = args.get("path") or args.get("file_path")
    return str(p) if p else None


def _paths_overlap(a: str, b: str) -> bool:
    """True if two paths are the same file or one contains the other."""
    import os
    a, b = os.path.normpath(a), os.path.normpath(b)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def _batch_is_parallel_safe(self, tool_calls: list[ToolCall]) -> bool:
    """A batch may run concurrently when every call is either a
    ``side_effect="read"`` tool or a path-scoped file tool, none is
    interactive, and no two path-scoped calls touch overlapping paths
    where at least one is a write (two reads of the same file are fine).
    Unclassified tools are treated as write-side — conservative."""
    if len(tool_calls) < 2:
        return False
    scoped: list[tuple[str, bool]] = []   # (normpath, is_write)
    for tc in tool_calls:
        name = tc.get("name") or ""
        tool_def = self._dispatch_by_name.get(name)
        if tool_def is None:
            return False
        if getattr(tool_def, "interactive", False):
            return False
        if name in self._SERIAL_READ_TOOLS:
            return False
        is_read = getattr(tool_def, "side_effect", "") == "read"
        is_scoped = name in self._PATH_SCOPED_READ \
            or name in self._PATH_SCOPED_WRITE
        if not is_read and not is_scoped:
            return False                  # unknown write-side → serial
        if is_scoped:
            path = self._call_path(tc)
            if path is None:
                return False              # path-scoped but no path → serial
            scoped.append((path, name in self._PATH_SCOPED_WRITE))
    # Conflict only when overlapping paths and at least one is a write.
    for i in range(len(scoped)):
        pi, wi = scoped[i]
        for j in range(i + 1, len(scoped)):
            pj, wj = scoped[j]
            if (wi or wj) and self._paths_overlap(pi, pj):
                return False
    return True


def _dispatch_parallel(self, tool_calls: list[ToolCall]) -> None:
    """Execute an all-read batch concurrently.

    Prepare and finish stay SERIAL and in batch order (callbacks,
    backstop counters, and the transcript are order-sensitive);
    only the tool functions themselves run on the pool. Duplicate
    signatures execute once — later twins reuse the first result
    via a duplicate marker, same as the sequential path.
    """
    from concurrent.futures import ThreadPoolExecutor

    preps = [self._prepare_dispatch(tc) for tc in tool_calls]
    first_by_sig: dict[str, int] = {}
    unique_idx: list[int] = []
    for i, prep in enumerate(preps):
        if prep["sig"] not in first_by_sig:
            first_by_sig[prep["sig"]] = i
            unique_idx.append(i)

    contents: dict[int, Any] = {}
    with ThreadPoolExecutor(
        max_workers=min(4, len(unique_idx)),
        thread_name_prefix="jaeger-tool",
    ) as pool:
        futures = {
            i: pool.submit(copy_context().run, self._execute_prepared, preps[i])
            for i in unique_idx
        }
        for i, fut in futures.items():
            try:
                contents[i] = fut.result()
            except Exception as exc:  # noqa: BLE001 — belt: execute() shouldn't raise
                contents[i] = {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "error_type": "tool_error",
                    "retryable": True,
                }

    for i, prep in enumerate(preps):
        owner = first_by_sig[prep["sig"]]
        if owner == i:
            self._finish_dispatch(prep, contents[owner])
        else:
            duplicate = {"ok": True, "duplicate_of": preps[owner]["activity_id"],
                         "note": "Identical call reused the first result; not executed again."}
            self.callbacks.on_tool_event(prep["name"], "result", {
                "call_id": prep["activity_id"], "result": duplicate, "elapsed_s": 0})
            self._append_message({
                "role": "tool",
                "tool_call_id": prep["call_id"],
                "name": prep["name"],
                "content": _stringify({
                    "ok": True,
                    "duplicate_of": preps[owner]["call_id"] or "(first)",
                    "note": (
                        "identical call deduplicated this "
                        "iteration — see that result"
                    ),
                }),
            })


def _schema_of(tool_def: Any) -> dict[str, Any] | None:
    try:
        return tool_def.args_model.model_json_schema()
    except Exception:  # noqa: BLE001 — no schema, no repair
        return None


def _prepare_dispatch(self, tc: ToolCall) -> dict[str, Any]:
    """Serial pre-dispatch step: name normalisation, backstop
    pre-count for write-side tools, start callback, pre-dispatch
    guardrail hook."""
    name = tc.get("name") or ""
    args = tc.get("arguments") or {}
    call_id = tc.get("id") or ""

    # Resolve the tool against THIS agent's dispatch map (built
    # from ``_all_tools`` at construction). The previous code
    # asked the global registry, which silently bypassed an
    # explicit ``tools=[...]`` allowlist — a model that named any
    # globally registered tool could get it dispatched even when
    # the agent was supposed to expose only ``[a, b, c]``.
    dispatch_map = self._dispatch_by_name

    # Normalise drifted tool names ONCE at the loop boundary — case
    # variants, separator swaps, ``_tool`` suffixes, ``CamelCase``.
    # No fuzzy matching: an unrecognised name returns unchanged and
    # surfaces a clean "unknown tool" error so the model can
    # self-correct, rather than silently dispatching a guess.
    if name and name not in dispatch_map:
        try:
            from jaeger_agent.dialects import normalize_tool_name
            valid = frozenset(dispatch_map.keys())
            normalised = normalize_tool_name(name, valid)
            if normalised != name and normalised in dispatch_map:
                name = normalised
                # Patch the tool_call in place so the loop's bookkeeping
                # (backstop signatures, post-dispatch hook) sees the
                # corrected name too.
                tc["name"] = name  # type: ignore[typeddict-item]
        except Exception:  # noqa: BLE001
            pass

    # Repair argument drift against the tool's own schema (aliases,
    # wrappers, a lone value) before anything counts or validates it.
    tool_def = dispatch_map.get(name)
    schema = _schema_of(tool_def)
    if schema and isinstance(args, dict):
        args = repair_tool_args(args, schema)
        if args != tc.get("arguments"):
            tc["arguments"] = args  # type: ignore[typeddict-item]

    # Backstop bookkeeping. Write-side tools are counted *before*
    # dispatch so a tight loop trips the ceiling immediately rather
    # than after one extra wasted call. READ tools defer to the
    # post-dispatch result-hash check in ``_finish_dispatch`` —
    # re-issuing the same read while the answer is CHANGING is
    # legitimate polling, not a loop, so only a same-result repeat
    # counts.
    sig = call_signature(name, args)
    is_read_tool = (
        tool_def is not None
        and getattr(tool_def, "side_effect", "") == "read"
    )
    if not is_read_tool:
        self._call_signature_counts[sig] = (
            self._call_signature_counts.get(sig, 0) + 1
        )

    budget_error = self._turn_budget.reserve_tool(self.last_prompt_tokens + self.last_completion_tokens) if self._turn_budget else None
    if budget_error:
        self.last_halt_reason = budget_error
    started = time.perf_counter()
    activity_id = uuid.uuid4().hex
    self.callbacks.on_tool_event(name, "start", {"call_id": activity_id, "arguments": args})
    self.callbacks.on_tool_progress(name, "start", args)
    # Pre-dispatch hook — guardrail returns optional guidance text.
    guidance = self.callbacks.on_before_tool_call(name, args)
    return {
        "name": name,
        "args": args,
        "call_id": call_id,
        "sig": sig,
        "tool_def": tool_def,
        "schema": schema,
        "is_read": is_read_tool,
        "guidance": guidance,
        "started": started,
        "activity_id": activity_id,
        "budget_error": budget_error,
    }


def _execute_prepared(self, prep: dict[str, Any]) -> Any:
    """The actual tool call — the only part safe to run off-thread
    for read-only tools. Exceptions become error-result dicts."""
    name = prep["name"]
    args = prep["args"]
    if self._interrupt_event.is_set():
        return {"ok": False, "error": "cancelled before dispatch", "retryable": False}
    if prep.get("budget_error"):
        return {"ok": False, "error": prep["budget_error"], "retryable": False}
    try:
        tool_def = prep["tool_def"]
        if tool_def is None:
            content: Any = unknown_tool_error(name, list(self._dispatch_by_name))
        elif (getattr(self, "plan_mode", False) and name not in _PLAN_MODE_ALLOWED
              and getattr(tool_def, "side_effect", "") != "read"):
            content = {"ok": False, "error_type": "plan_mode", "retryable": False,
                       "error": f"plan mode is on (read-only): {name} can change "
                       "things, so it was not run. Keep using read-only tools to "
                       "investigate, then present a step-by-step plan for the "
                       "user to approve instead of doing it."}
        else:
            content = (
                missing_args_error(name, args, prep["schema"]) if prep.get("schema") else None
            ) or tool_def.dispatch(args)
    except Exception as exc:  # noqa: BLE001 — surfaced to the model
        # Tag safety/permission failures distinctly so the model
        # (and the latency log) can tell "retry with different
        # args" from "user said no, don't try again". The legacy
        # generic-catch lumped them together and the model would
        # cheerfully retry a denied PRIVILEGED call.
        err_type = "tool_error"
        retryable = True
        required_tier: str | None = None
        try:
            from jaeger_os.core.safety.permissions import (
                PermissionDenied,
                ConfirmationRequired,
                HumanOverrideRequired,
            )
            if isinstance(exc, (PermissionDenied,
                                ConfirmationRequired,
                                HumanOverrideRequired)):
                err_type = "permission_denied"
                retryable = False
                required_tier = getattr(exc, "tier", None) or getattr(
                    exc, "required_tier", None,
                )
        except Exception:  # noqa: BLE001 — never break the loop over typing
            pass
        # Hardline guard refusals (run_shell catastrophic-command
        # blocklist) come back as a typed dict, not an exception;
        # they don't land here. But if a future refusal layer
        # raises, treat it the same as permission_denied.
        content = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "error_type": err_type,
            "retryable": retryable,
        }
        if required_tier:
            content["required_tier"] = str(required_tier)
    return content


def _finish_dispatch(self, prep: dict[str, Any], content: Any) -> None:
    """Serial post-dispatch step: truncation, hooks, observability,
    backstop counting, warning injection, append. Must run in batch
    order — counters and the transcript are order-sensitive."""
    name = prep["name"]
    args = prep["args"]
    call_id = prep["call_id"]
    sig = prep["sig"]
    is_read_tool = prep["is_read"]
    guidance = prep["guidance"]
    started = prep["started"]

    self.callbacks.on_tool_event(name, "result", {
        "call_id": prep["activity_id"], "result": content,
        "elapsed_s": round(time.perf_counter() - started, 6)})

    # Per-tool-result oversize guard. A single ``run_shell`` dump
    # or screenshot can dominate the next turn's context; cap it
    # here so the history-trim pass downstream isn't fighting a
    # losing battle. Runs before the user-provided after_tool_call
    # hook so an external budget (if any) sees the trimmed shape.
    if self.context_guard is not None:
        content, truncated = self.context_guard.truncate_oversized_result(content)
        if truncated:
            self.callbacks.on_thinking(
                f"[context-guard] truncated oversized {name!r} result"
            )

    # Post-dispatch hook — budget can substitute a pointer if the
    # payload is oversized. ``None`` means "leave content alone".
    replacement = self.callbacks.on_after_tool_call(name, args, content)
    if replacement is not None:
        content = replacement
    if guidance:
        content = _merge_guidance(content, guidance)

    elapsed = time.perf_counter() - started
    self.callbacks.on_tool_progress(
        name, "done", {"elapsed_s": round(elapsed, 3)},
    )

    # Passive observer for the tool_calls audit table. Determine
    # ok/error from the final content shape: dispatch-raised paths
    # built a ``{"ok": False, "error": ...}`` dict above; a tool
    # returning a successful payload won't carry ``"ok": False``.
    _ok = True
    _err: str | None = None
    if isinstance(content, dict) and content.get("ok") is False:
        _ok = False
        _err = str(content.get("error") or "") or None
    if _ok:
        # Verify-gate bookkeeping: the claim-vs-action check compares
        # the final answer's claims against what actually succeeded.
        self._turn_tool_successes.add(name)
    self.callbacks.on_tool_done(
        name, dict(args) if isinstance(args, dict) else {},
        content, _ok, _err, round(elapsed, 6),
    )

    # Usage counters (``logs/usage.json``). ``record_skill`` was wired
    # up from the skill tool, but its tool counterpart had no callers
    # anywhere — so the sidecar's ``"tools"`` map stayed permanently
    # empty and ``/usage`` could only ever report skill views. This is
    # the single point every dispatched tool passes through with its
    # outcome and duration already resolved, so count it here rather
    # than at each call site. Best-effort: telemetry never breaks a turn.
    try:
        from jaeger_agent.core.usage import record_tool
        record_tool(name, ok=_ok, elapsed=elapsed)
    except Exception:  # noqa: BLE001
        pass

    # File-mutation verifier bookkeeping: remember failures per
    # (tool, path); a later SUCCESS on the same target supersedes.
    # Un-superseded failures surface in the final-answer footer.
    # A plan-mode refusal is not a failure the operator needs flagged.
    if name in _MUTATION_TOOLS and not (
            isinstance(content, dict) and content.get("error_type") == "plan_mode"):
        target = ""
        if isinstance(args, dict):
            target = str(args.get("path") or args.get("file") or "")
        mkey = (name, target)
        if _ok:
            self._failed_mutations.pop(mkey, None)
        else:
            self._failed_mutations[mkey] = (_err or "failed")[:120]

    # Failure-signature tracking — only meaningful when the tool
    # returns an explicit failure dict. Successful calls drop out
    # of this counter via ``semantic_failure_signature``'s None
    # return.
    fail_sig = semantic_failure_signature(name, args, content)
    if fail_sig is not None:
        self._failure_signature_counts[fail_sig] = (
            self._failure_signature_counts.get(fail_sig, 0) + 1
        )

    # Deferred identical-call counting for READ tools: a repeat
    # only counts when the result is byte-identical to the last
    # one (no progress). A changed result resets the streak.
    if is_read_tool:
        result_hash = _hash_result(content)
        if self._read_result_hashes.get(sig) == result_hash:
            self._call_signature_counts[sig] = (
                self._call_signature_counts.get(sig, 0) + 1
            )
        else:
            self._read_result_hashes[sig] = result_hash
            self._call_signature_counts[sig] = 1

    # Convergence stalls (reads without acting, edits without a run,
    # failing commands in a row) — one in-band warning each per turn.
    stall = self._convergence.record(name, args, _ok, is_read_tool)
    if stall:
        content = _merge_guidance(content, stall)

    # Warn-before-halt: when this call is one step from tripping
    # the backstop, ride guidance on the result so the model can
    # change course instead of dying at the halt. Never blocks.
    warning = loop_warning(
        self._call_signature_counts,
        self._failure_signature_counts,
        sig=sig,
        fail_sig=fail_sig,
    )
    if warning:
        content = _merge_guidance(content, warning)

    # Outside text (web, browser, connected servers) reaches the model as
    # labelled data. Our own loop-guard guidance stays outside that block,
    # or the label would tell the model to ignore it.
    # ponytail: guidance merged into a plain-string result stays inside the
    # block; the untrusted tools all return dicts today.
    own_guidance = ""
    if (is_untrusted_tool(name) and isinstance(content, dict)
            and content.get("loop_guard")):
        own_guidance = "\n\n" + str(content["loop_guard"])
        content = {k: v for k, v in content.items() if k != "loop_guard"}
    text = content if isinstance(content, str) else _stringify(content)
    self._append_message({
        "role": "tool",
        "tool_call_id": call_id,
        "name": name,
        "content": protect_tool_result(name, text) + own_guidance,
    })
