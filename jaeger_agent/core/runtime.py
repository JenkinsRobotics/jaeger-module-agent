"""The built-in core runtime — a brain from configuration alone.

This is what makes ``jaeger-agent`` a MODULE rather than a library: an
application declares the mind slot in its ``jaeger.toml``, sets a
provider and model in the ``agent`` config group, and gets a working
agentic loop on the bus without writing any glue.

    [[node]]
    id = "mind"
    slot = "mind"
    config_key = "agent"

Applications that own their own model pipeline (JaegerAI does — it
manages instances, memory, personas, and in-process weights) point
``runtime_factory`` at their own ``create_runtime`` instead. Both paths
satisfy the same :class:`~jaeger_agent.core.contracts.AgentRuntime` protocol,
so :class:`~jaeger_agent.core.node.MindNode` never knows which it got.

SCOPE. Configuration selects a cloud/OpenAI-compatible provider or local GGUF/
MLX weights. Local model loading is lazy. Applications that already own a model
may inject an adapter or supply their own runtime through the public contract.

Tools are whatever is in the process-wide registry at turn time — the
host app, its skills, and any connected module register into it. This
runtime deliberately registers none of its own.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
import os
import pathlib
import time
import threading
from urllib.parse import urlsplit
from typing import Any, Mapping

from .config import AgentConfig
from .contracts import TurnResult
from ..loop.callbacks import AgentCallbacks
from ..loop.jaeger_agent import JaegerAgent


#: Conventional environment variable per provider, used when the config
#: does not name one explicitly. Local servers need no key at all.
_DEFAULT_KEY_ENV = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

#: Providers that load weights from disk rather than dialling an
#: endpoint. Spelled several ways because the config field, the
#: adapter's diagnostic name, and habit all differ.
_LOCAL_WEIGHT_PROVIDERS = frozenset({"llama_cpp", "llama-cpp", "local", "local-llama"})


def _load_skills(workspace: Any) -> Any:
    """Register the shipped skill corpus, the way tools self-register.

    The module ships 107 skills AND the loader, and until 0.11 nothing
    ran it: an embedder got a `use_skill` tool over an empty corpus,
    while `import jaeger_agent` had already armed ~94 tools. That
    asymmetry showed up as a measurable hole — skill cases in the
    benchmark failed against a bare module for no reason other than
    nobody having called the loader.

    Here rather than at import time because loading needs a workspace,
    and a workspace should not be minted by an import.

    Smoke tests are skipped: they fork a subprocess per code-skill and
    the corpus is the one shipped inside this package, already tested at
    release. An application installing UNTRUSTED instance skills should
    call ``load_and_register(..., run_smoke_tests=True)`` itself — that
    gate exists for skills whose provenance you do not control.
    """
    # JAEGER_AGENT_NO_TOOLS counts here too, and that is not a courtesy.
    # Skills register TOOLS — the shipped computer_use skill alone adds
    # ten, including computer_click, computer_type_text, computer_press_key
    # and computer_read_screen. An embedder that asked for a bare chat
    # loop and got desktop control back through the skill loader has been
    # handed a capability it declined, not merely ~1,000 tokens of schema
    # it did not budget for. Found reviewing Mochi, whose chat_only()
    # correctly suppressed 96 tools and then received 10 anyway.
    if os.environ.get("JAEGER_AGENT_NO_SKILLS") or os.environ.get("JAEGER_AGENT_NO_TOOLS"):
        return None
    try:
        from ..skill_registry.skill_loader import load_and_register

        return load_and_register(None, workspace, run_smoke_tests=False)
    except Exception:  # noqa: BLE001 — a broken skill must not stop the brain
        return None


def _select_config(raw: Mapping[str, Any] | None) -> AgentConfig:
    """Build an :class:`AgentConfig` from a node's config mapping.

    Node config carries host-owned keys too (``instance_name``, and
    whatever else an app threads through), so unknown keys are dropped
    rather than rejected — ``AgentConfig`` itself stays ``extra="forbid"``
    so a typo inside the agent group is still caught.
    """
    data = dict(raw or {})
    known = {k: v for k, v in data.items() if k in AgentConfig.model_fields}
    return AgentConfig.model_validate(known)


def build_adapter(cfg: AgentConfig) -> Any:
    """Config → provider adapter. Raises if the provider needs a key it can't find."""
    provider = (cfg.provider or "llama_cpp").strip().lower()
    key_env = cfg.api_key_env or _DEFAULT_KEY_ENV.get(provider, "")
    api_key = os.environ.get(key_env, "") if key_env else ""
    base_url = cfg.base_url or None

    # The default. Weights load in-process — no server, no key, no
    # network — which is what makes a robot with this module installed
    # able to think on its own hardware.
    if provider in _LOCAL_WEIGHT_PROVIDERS:
        if not cfg.model_path:
            raise RuntimeError(
                f"agent.provider={provider!r} runs GGUF weights in-process and "
                f"needs agent.model_path pointing at a .gguf file. To use a "
                f"served model instead, set provider to lmstudio/ollama/"
                f"anthropic/openai."
            )
        path = pathlib.Path(cfg.model_path).expanduser()
        if not path.exists():
            raise RuntimeError(f"agent.model_path does not exist: {path}")
        from ..adapters.local_llama import LocalLlamaAdapter

        return LocalLlamaAdapter(
            # Under llama_cpp `model` is only a diagnostic label; the
            # path is what selects the weights. Default it to the
            # filename so /runtime shows something recognisable.
            model=cfg.model or path.stem,
            model_path=path,
            llama_kwargs={"n_ctx": cfg.ctx, "n_gpu_layers": cfg.gpu_layers},
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
        )

    if provider == "mlx":
        if not cfg.model_path:
            raise ValueError("MLX requires a local model directory or Hugging Face model id in model_path")
        from ..adapters.mlx import MLXAdapter
        return MLXAdapter(model_path=cfg.model_path, model_name=cfg.model or cfg.model_path,
                          defaults={"max_tokens": cfg.max_tokens})

    if provider == "anthropic":
        if not api_key:
            raise RuntimeError(
                f"agent.provider='anthropic' needs an API key; set "
                f"${key_env or 'ANTHROPIC_API_KEY'} or agent.api_key_env"
            )
        from ..adapters.anthropic import AnthropicAdapter

        return AnthropicAdapter(
            api_key=api_key,
            model=cfg.model or "claude-sonnet-4-6",
            max_tokens=cfg.max_tokens,
            timeout_s=cfg.timeout_s,
            base_url=base_url,
        )

    # Everything else rides the OpenAI-compatible surface. Local servers
    # (ollama / lmstudio) authenticate with nothing, so a missing key is
    # only fatal when talking to a hosted endpoint.
    if not api_key and not base_url and provider in _DEFAULT_KEY_ENV:
        raise RuntimeError(
            f"agent.provider={provider!r} needs an API key; set "
            f"${key_env} or agent.api_key_env, or point agent.base_url "
            f"at a local server"
        )
    from ..adapters.openai import OpenAIAdapter

    return OpenAIAdapter(
        provider=provider,
        model=cfg.model or "gpt-4o-mini",
        api_key=api_key or ("local" if base_url and urlsplit(base_url).hostname in {"127.0.0.1", "localhost", "::1"} else None),
        base_url=base_url,
        max_tokens=cfg.max_tokens,
        temperature=cfg.temperature,
        timeout_s=cfg.timeout_s,
    )


class DefaultAgentRuntime:
    """A config-built agent loop, one conversation per session key.

    :class:`JaegerAgent` owns its transcript, so a session is an agent.
    They are built lazily — a bus with five idle sessions costs nothing
    until each one speaks.
    """

    def __init__(
        self,
        *,
        bus: Any = None,
        config: Mapping[str, Any] | None = None,
        adapter: Any = None,
    ) -> None:
        self.bus = bus
        self.config = _select_config(config)
        from ..util import shell_sandbox
        shell_sandbox.configure(self.config.shell_sandbox)
        # Building an agent is the moment a workspace becomes necessary —
        # ~40 tools resolve paths through it. Doing it here rather than
        # lazily inside _require_layout keeps directory creation out of
        # read-only status probes, and keeps it to one predictable place.
        #
        # Lands at <cwd>/.jaeger_agent: with the project, never in the
        # home directory or a temp dir. An application that binds its own
        # instance first keeps it — ensure_bound is idempotent.
        from .workspace import ensure_bound

        workspace = ensure_bound()
        self.workspace = workspace
        self.skills = _load_skills(workspace)
        # A caller-supplied adapter wins — this is the seam for
        # in-process weights the config language cannot describe.
        self._adapter = adapter
        self._vision_handler: Any = None
        self._sessions: dict[str, JaegerAgent] = {}
        self._events: Any = None
        self._closed = False
        self.extra_tools = []
        self.host_services = {}
        # Optional host-owned policy. Embedded runtimes inherit their caller by default.
        self.permission_policy = None
        self.last_usage = {}
        self.store = None
        self.helpers = None
        if self.config.persist_sessions or self.config.record_history or self.config.helpers_enabled:
            from .runtime_store import RuntimeStore
            self.store = RuntimeStore(workspace.memory_dir / "runtime.sqlite3")
        if self.config.helpers_enabled:
            from .helpers import BoundedHelpers
            self.helpers = BoundedHelpers(self.store, max_workers=self.config.helper_workers,
                                          timeout_s=self.config.helper_timeout_s, workspace=workspace,
                                          allow_writes=self.config.helper_workspace_writes and not self.config.read_only_tools)

    def start(self, *, events: Any = None, bus: Any = None) -> None:
        """Optional lifecycle hook — the bridge hands us its event sink.

        Without this, ``module.yaml``'s ``produces: [/sense/tool,
        /sense/activity]`` would be a promise nothing keeps: the loop
        fires callbacks, but with nowhere to send them a surface sees a
        turn as one silent gap between question and answer.
        """
        self._events = events
        if bus is not None:
            self.bus = bus

    def _callbacks(self) -> AgentCallbacks:
        """Forward loop callbacks onto the bus as typed events."""
        events = self._events
        if events is None:
            return AgentCallbacks()

        # Hosts opting into structured evidence get original results and stable
        # execution IDs. Older bus/TUI hosts keep their established callbacks.
        if callable(getattr(events, "tool_record", None)):
            from .tool_activity import ToolActivity
            return AgentCallbacks(tool_event=ToolActivity(events.tool_record),
                thinking=lambda text: events.activity("thinking", str(text)[:8000]),
                step=lambda index, message: events.activity("model_step", f"Model round {index}"))

        started: dict[str, float] = {}

        def tool_progress(name: str, phase: str, data: Any) -> None:
            if phase == "start":
                started[name] = time.monotonic()
                events.tool(name, "start", detail=json.dumps({"arguments": data}, default=str)[:8000])
                return
            # The loop times the call itself and passes the number in
            # ``data``; prefer it over timing from here, which also
            # counts however long this callback waited to be scheduled.
            elapsed = 0.0
            if isinstance(data, Mapping) and "elapsed_s" in data:
                elapsed = float(data["elapsed_s"] or 0.0)
            else:
                elapsed = time.monotonic() - started.pop(name, time.monotonic())
            started.pop(name, None)
            events.tool(name, phase, elapsed_s=elapsed)

        def thinking(state: str) -> None:
            events.activity("thinking", str(state)[:8000])

        def step(index, message):
            events.activity("model_step", f"Model round {index}")

        def tool_done(name, args, content, ok, error, elapsed_s):
            observer = getattr(events, "tool_result", None)
            if observer:
                observer(name, elapsed_s=elapsed_s,
                         detail=json.dumps({"ok": ok, "result": content, "error": error}, default=str)[:12000])

        return AgentCallbacks(tool_progress=tool_progress, thinking=thinking, step=step, tool_done=tool_done)

    @property
    def adapter(self) -> Any:
        if self._adapter is None:
            self._adapter = build_adapter(self.config)
        if self.config.helpers_enabled:
            from .helpers import SerializedAdapter
            if not isinstance(self._adapter, SerializedAdapter):
                self._adapter = SerializedAdapter(self._adapter)
        self._apply_vision_handler(self._adapter)
        return self._adapter

    def _apply_vision_handler(self, adapter: Any) -> None:
        handler = self._vision_handler
        if handler is None:
            return
        configure = getattr(adapter, "configure_vision", None)
        if callable(configure):
            configure(handler)
            return
        llama_kwargs = getattr(adapter, "llama_kwargs", None)
        if isinstance(llama_kwargs, dict) and getattr(adapter, "_llama", None) is None:
            llama_kwargs["chat_handler"] = handler

    def configure_vision(self, chat_handler: Any) -> None:
        """Attach a local llama.cpp projector before the first model call."""
        self._vision_handler = chat_handler
        if self._adapter is not None:
            self._apply_vision_handler(self._adapter)

    def agent_for(self, session_key: str, *, system_prompt: str = "") -> JaegerAgent:
        """The agent owning ``session_key``'s transcript, built on first use."""
        agent = self._sessions.get(session_key)
        if agent is None:
            from ..loop.budget import TurnLimits
            from ..util.context_guard import ContextBudget, ContextGuard
            guard = ContextGuard(ContextBudget(ctx_window=self.config.ctx,
                reserve_for_completion=min(self.config.max_tokens, self.config.ctx // 2),
                artifact_dir=self.workspace.logs_dir / "tool_results",
                prune_stale_results=self.config.prune_stale_results)) if self.config.context_protection else None
            agent = JaegerAgent(
                adapter=self.adapter,
                system_prompt=self.config.system_prompt or system_prompt,
                # ``None`` preserves the existing fully agentic registry path.
                # An explicit empty list locks the chatbot path to zero tools
                # without changing global registration or the agentic default.
                tools=None if self.config.tools_enabled else [],
                max_iterations=self.config.max_iterations,
                callbacks=self._callbacks(),
                context_guard=guard,
                turn_limits=TurnLimits(self.config.max_tool_calls, self.config.turn_timeout_s,
                                       self.config.turn_token_budget),
            )
            from ..loop.runtime_bridge import default_stall_s
            agent.stale_call_timeout_s = default_stall_s(self.adapter)
            if self.config.persist_sessions and self.store:
                agent.messages = self.store.load(session_key)
            if self.store and self.config.persist_sessions:
                from .runtime_store import TASK_CONTEXT
                agent.callbacks.checkpoint = lambda messages: self.store.checkpoints.save(
                    (TASK_CONTEXT.get() or {}).get('id'), messages)
            self._sessions[session_key] = agent
        self._configure_tools(session_key, agent)
        # Host-owned identity can change between turns without dropping history
        # or replacing the model. Never mutate pack identity or permissions.
        from .instance import identity_name
        name = self.host_services.get("identity_name", lambda: identity_name(self.workspace))()
        if name:
            previous = getattr(agent, "_host_identity_prefix", "")
            base = agent.system_prompt
            if previous and base.startswith(previous):
                base = base[len(previous):]
            prefix = f"Your name is {json.dumps(str(name), ensure_ascii=False)}.\n"
            agent.system_prompt = prefix + base
            agent._host_identity_prefix = prefix
        return agent

    def update_persona(self, session_key, system_prompt):
        """Replace presentation instructions between turns, retaining the transcript."""
        agent = self.agent_for(session_key)
        previous = agent.system_prompt
        agent.system_prompt = system_prompt
        try:
            # A new persona invalidates the local model's large system/tool prefix.
            # Prefill it before acknowledging the swap, outside turn stale timers.
            self.warmup(session_key=session_key)
        except Exception:
            agent.system_prompt = previous
            raise

    def _configure_tools(self, session_key, agent):
        if not self.config.tools_enabled:
            agent._all_tools, agent._dispatch_by_name = [], {}
            agent._tools_filter_locked = True
        elif self.config.read_only_tools or self.config.disabled_tools or self.helpers or self.extra_tools or self.host_services.get("session_tools") or getattr(agent, "_tools_filter_locked", False):
            from jaeger_os.core.tools.tool_registry import get_tools
            from ..loop.jaeger_agent import _exclude_beta
            tools = _exclude_beta(get_tools()) + list(self.extra_tools)
            if self.helpers:
                tools += self.helpers.tools(session_key, agent)
            tools = list({t.name: t for t in tools}.values())
            agent._all_tools = [t for t in tools if t.name not in self.config.disabled_tools
                                and (not self.config.read_only_tools or t.side_effect == "read")]
            session_filter = self.host_services.get("session_tools")
            if session_filter:
                agent._all_tools = session_filter(session_key, agent._all_tools)
            from .runtime_store import TASK_CONTEXT
            if (TASK_CONTEXT.get() or {}).get('kind') == 'helper_followup':
                agent._all_tools = [t for t in agent._all_tools if t.name != 'delegate_task']
            agent._dispatch_by_name = {t.name: t for t in agent._all_tools}
            agent._tools_filter_locked = True

    def _turn(self, text, *, session_key, on_delta=None, system_prompt="", content=None):
        if self._closed:
            return TurnResult(error="runtime is closed", outcome="failed")
        agent = None
        timer = None
        expired = threading.Event()
        result = TurnResult()
        try:
            agent = self.agent_for(session_key, system_prompt=system_prompt)
            agent.callbacks.stream_delta = on_delta
            from .cancellation import current_cancellation, turn_cancellation
            cancel = current_cancellation() or threading.Event()
            def deadline():
                expired.set()
                cancel.set()
            timer = threading.Timer(self.config.turn_timeout_s, deadline)
            timer.daemon = True
            timer.start()
            from jaeger_os.core.safety.permissions import use_policy
            policy = use_policy(self.permission_policy) if self.permission_policy is not None else nullcontext()
            from .host_services import use_services
            with turn_cancellation(cancel), policy, use_services(self.host_services):
                result.text = agent.run_turn(text, content=content)
            if expired.is_set():
                agent.last_halt_reason = "turn time budget exhausted"
            result.halt_reason = agent.last_halt_reason
            if result.halt_reason:
                result.outcome = "interrupted" if result.halt_reason == "interrupted" else "incomplete"
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            result.outcome = "failed"
        finally:
            if timer:
                timer.cancel()
            if agent is not None:
                agent.callbacks.stream_delta = None
                result.usage = {"prompt_tokens": agent.last_prompt_tokens,
                                "completion_tokens": agent.last_completion_tokens,
                                "model_rounds": agent.last_iteration_count}
                self.last_usage = result.usage
                if self.config.persist_sessions and self.store:
                    self.store.save(session_key, agent.messages)
            if (self.config.persist_sessions or self.config.record_history) and self.store:
                self.store.record(session_key, text, result.text, result.outcome, result.error)
        return result

    def warmup(
        self,
        *,
        session_key: str = "default",
        system_prompt: str = "",
    ) -> bool:
        """Warm an in-process adapter without adding a fake conversation turn.

        Cloud/served adapters deliberately have no warmup hook: issuing a
        synthetic billable request at application startup would be surprising.
        Local adapters can compile kernels, allocate their graph, and prefill the
        stable system/tool prefix here while the agent transcript stays empty.
        """
        if self._closed:
            raise RuntimeError("runtime is closed")
        agent = self.agent_for(session_key, system_prompt=system_prompt)
        warm = getattr(agent.primary_adapter, "warmup", None)
        if not callable(warm):
            return False
        warm(system_prompt=agent.system_prompt, tools=agent.tools)
        return True

    # ── AgentRuntime protocol ────────────────────────────────────────

    def run_turn(
        self, text: str, *, session_key: str = "default", on_delta: Any = None,
    ) -> TurnResult:
        """Run one turn. ``on_delta`` gets the reply's text as it is written."""
        return self._turn(text, session_key=session_key, on_delta=on_delta)

    def run_multimodal_turn(
        self,
        content: Any,
        *,
        text: str,
        system_prompt: str = "",
        session_key: str = "default",
        on_delta: Any = None,
    ) -> TurnResult:
        """Run image+text or structured-text content through the same agent.

        The visible ``text`` drives routing/verification while ``content`` is
        the exact provider payload.  Both land in the runtime-owned transcript;
        no framework history is involved.
        """
        return self._turn(text, session_key=session_key, on_delta=on_delta,
                          system_prompt=system_prompt, content=content)

    def prime(self, session_key: str, examples: Any) -> None:
        """Open a conversation with example exchanges, each ``(user_text,
        reply, calls)`` as :meth:`note` takes them. They are shown once:
        nothing is added to a conversation that already has a line in it."""
        agent = self._sessions.get(session_key)
        if agent is not None and not agent.messages:
            for user_text, reply, calls in examples:
                self.note(session_key, user_text, reply, calls=calls)

    def note(self, session_key: str, user_text: str, reply: str, *,
             calls: Any = ()) -> None:
        """Put one exchange that no turn produced into an open conversation,
        as a user line and the reply to it: a performed scene, or an example
        of how a turn should go.

        ``calls`` are tool calls the reply made, each ``(name, arguments,
        result)``; they are stored as a turn of the agent's own stores them,
        so the model sees its own call form.
        """
        agent = self._sessions.get(session_key)
        if agent is None:
            return
        said: dict[str, Any] = {"role": "assistant", "content": reply}
        results = []
        for index, (name, args, result) in enumerate(calls):
            said.setdefault("tool_calls", []).append(
                {"id": f"example_{index}", "name": name, "args": dict(args)})
            results.append({"role": "tool", "tool_call_id": f"example_{index}",
                            "name": name, "content": json.dumps(result)})
        agent.messages += [{"role": "user", "content": user_text}, said, *results]

    def clear_session(self, session_key: str) -> None:
        """Discard one conversation without closing the shared runtime."""
        agent = self._sessions.pop(session_key, None)
        if agent is not None:
            agent.interrupt()
        if getattr(self, "helpers", None):
            self.helpers.cancel(parent=session_key)
        if self.store:
            self.store.reset(session_key)

    def steer(self, text: str) -> bool:
        """Mid-turn redirect. Only a session actually running can take one."""
        return any(agent.steer(text) for agent in self._sessions.values())

    def steer_with_receipt(self, text: str, *, session_key: str, on_applied) -> bool:
        """Redirect only this conversation, acknowledging at a model boundary."""
        agent = self._sessions.get(session_key)
        return bool(agent and agent.steer(text, on_applied=on_applied))

    def interrupt(self, *, session_key: str) -> None:
        """Cancel only the selected session; do not construct an idle agent."""
        agent = self._sessions.get(session_key)
        if agent is not None:
            agent.interrupt()
        if getattr(self, "helpers", None):
            self.helpers.cancel(parent=session_key)

    def health(self) -> dict[str, Any]:
        # Report the ADAPTER's model label, not the config field. Under
        # llama_cpp the config names a path and leaves `model` empty, so
        # reading config here showed a blank model on the default
        # provider — the one case where an operator most needs to know
        # which weights actually loaded.
        model = self.config.model
        if self._adapter is not None:
            model = str(getattr(self._adapter, "model", "") or model)
        return {
            "implementation": "jaeger-agent",
            "provider": self.config.provider,
            "model": model,
            "sessions": len(self._sessions),
            # Observability must not create a session (or restore history in a
            # custom runtime) merely because the caller asks for health.
            "tools": len(next(iter(self._sessions.values())).tool_names()) if self._sessions else 0,
        }

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for agent in self._sessions.values():
            agent.interrupt()
        from ..background.pty_sessions import manager as pty_sessions
        pty_sessions.close_all()  # interactive terminals do not outlive the agent
        if self.helpers:
            self.helpers.close()
        self._sessions.clear()
        self._vision_handler = None
        adapter, self._adapter = self._adapter, None
        close = getattr(adapter, "close", None)
        if callable(close):
            close()
        if self.store:
            self.store.close()


def create_runtime(
    *, bus: Any = None, config: Mapping[str, Any] | None = None, **kwargs: Any
) -> DefaultAgentRuntime:
    """Factory named by ``module.yaml`` and by :class:`MindNode`'s default."""

    return DefaultAgentRuntime(bus=bus, config=config, **kwargs)


__all__ = ["DefaultAgentRuntime", "create_runtime", "build_adapter"]
