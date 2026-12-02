"""Adapt the public AgentRuntime to multimodal input without duplicating memory."""
from __future__ import annotations
import inspect
from typing import Any, Mapping
from .contracts import AgentRuntime, normalize_turn_result

def _plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in reversed(content):
            if isinstance(block, Mapping) and block.get("type") == "text":
                return str(block.get("text") or "")
    return str(content)


class AgentRuntimeBrain:
    """Present an AgentRuntime through the playground node interface.

    ``remember`` is intentionally empty: the runtime's per-session agent owns
    the transcript.  Keeping the old eight-exchange log as well would submit
    every prior turn twice.
    """

    def __init__(self, runtime: AgentRuntime, session_key: str) -> None:
        self.runtime = runtime
        self._base_session_key = session_key
        self._generation = 0
        self.llm = None

    @property
    def session_key(self) -> str:
        suffix = f":{self._generation}" if self._generation else ""
        return f"{self._base_session_key}{suffix}"

    @property
    def history(self) -> list:
        return []

    def load(
        self,
        chat_handler=None,
        say=print,
        *,
        system_prompt: str = "",
        **_kwargs: Any,
    ) -> None:
        configure = getattr(self.runtime, "configure_vision", None)
        if chat_handler is not None and callable(configure):
            configure(chat_handler)
        say("using injected AgentRuntime (runtime-owned conversation memory)")
        warmup = getattr(self.runtime, "warmup", None)
        if callable(warmup):
            say("warming AgentRuntime brain…")
            warmup(session_key=self.session_key, system_prompt=system_prompt)

    @property
    def streams(self) -> bool:
        """Whether the runtime can hand out a reply while it is written."""
        turn = getattr(self.runtime, "run_multimodal_turn", None) or self.runtime.run_turn
        try:
            return "on_delta" in inspect.signature(turn).parameters
        except (TypeError, ValueError):
            return False

    def answer(self, content: Any, system: str, on_delta: Any = None) -> str:
        extra = {} if on_delta is None else {"on_delta": on_delta}
        multimodal = getattr(self.runtime, "run_multimodal_turn", None)
        if callable(multimodal):
            value = multimodal(
                content,
                text=_plain_text(content),
                system_prompt=system,
                session_key=self.session_key,
                **extra,
            )
        elif isinstance(content, str):
            value = self.runtime.run_turn(
                content, session_key=self.session_key, **extra)
        else:
            raise RuntimeError(
                "the injected AgentRuntime does not accept image content; "
                "implement run_multimodal_turn() or disable vision"
            )
        result = normalize_turn_result(value)
        if result.error:
            raise RuntimeError(result.error)
        return result.text.strip()

    def remember(self, _user_text: str, _reply: str) -> None:
        """No-op: AgentRuntime is the sole conversation-memory owner."""

    def note(self, user_text: str, reply: str) -> None:
        """Something said outside a turn (a performed scene) joins the
        runtime's transcript, when the runtime keeps one that can take it."""
        note = getattr(self.runtime, "note", None)
        if callable(note):
            note(self.session_key, user_text, reply)

    def prime(self, examples: Any) -> None:
        """Open this conversation with example exchanges, when the runtime
        keeps a transcript that can take them and the conversation is empty."""
        prime = getattr(self.runtime, "prime", None)
        if callable(prime):
            prime(self.session_key, examples)

    def switch(self, session_key: str) -> None:
        """Move to another conversation; the one left behind stays as it is."""
        self._base_session_key = session_key
        self._generation = 0

    def clear(self) -> None:
        clear = getattr(self.runtime, "clear_session", None)
        if callable(clear):
            clear(self.session_key)
        self._generation += 1

    def close(self) -> None:
        self.runtime.close()
