"""Prompt -> toolset routing (auto-load-on-intent). Model-free: these
check what the router would put in view, not what a model does with it."""

from __future__ import annotations

import pytest

import jaeger_agent.tools  # noqa: F401 — registers the built-in tools
from jaeger_agent import JaegerAgent, ProviderAdapter, register_tool
from jaeger_agent.bench import CASES, UMBRELLA_EQUIVALENTS
from jaeger_agent.skill_registry import toolset_routing, toolset_scoping
from jaeger_agent.skill_registry.toolset_routing import ROUTES, route
from jaeger_agent.skill_registry.toolset_scoping import CORE, TOOLSETS
from jaeger_os.core.tools import tool_registry
from jaeger_os.core.tools.tool_registry import get_tools

# Snapshot at collection, before any test's clear_registry() runs.
REGISTERED = frozenset(t.name for t in get_tools())


def _visible(routed: set[str]) -> set[str]:
    """What the agent shows with scoping on: CORE + routed groups."""
    return {n for n in REGISTERED
            if n in CORE or any(n in TOOLSETS[ts] for ts in routed)}


def test_every_routed_group_is_a_real_toolset_of_registered_tools():
    for group in ROUTES:
        assert group in TOOLSETS, group
        assert TOOLSETS[group] & REGISTERED, f"{group} has no registered tool"
    assert {"load_tools", "describe_tool", "list_tools"} <= CORE & REGISTERED


@pytest.mark.parametrize("value,on", [
    (None, False), ("0", False), ("1", False), ("route", True), ("ROUTE", True),
])
def test_routing_is_opt_in(monkeypatch, value, on):
    monkeypatch.delenv("JAEGER_FULL_TOOLS", raising=False)
    if value is None:
        monkeypatch.delenv("JAEGER_TOOLSET_SCOPING", raising=False)
    else:
        monkeypatch.setenv("JAEGER_TOOLSET_SCOPING", value)
    assert toolset_routing.routing_enabled() is on
    assert toolset_scoping._scoping_enabled() is (value not in (None, "0"))
    monkeypatch.setenv("JAEGER_FULL_TOOLS", "1")
    assert toolset_routing.routing_enabled() is False


def _corpus_walk():
    """Replay the corpus as the runner does (one agent per session, the
    routed set growing within it). Yields (case, visible, plain_scoped)."""
    routed_by_session: dict[str, set[str]] = {}
    for case in CASES:
        routed = routed_by_session.setdefault(case.session or case.id, set())
        routed.update(route(case.prompt))
        yield case, _visible(routed), _visible(set())


def test_routing_never_hides_a_tool_a_corpus_case_needs():
    misses = [
        (case.id, tool)
        for case, visible, _ in _corpus_walk()
        for tool in case.expected_tools
        if not ({tool} | UMBRELLA_EQUIVALENTS.get(tool, set())) & visible
    ]
    assert misses == [], f"{len(misses)} corpus case(s) would lose a needed tool: {misses}"


def test_routing_never_surfaces_a_forbidden_tool():
    surfaced = [(case.id, sorted((visible - plain) & set(case.forbidden_tools)))
                for case, visible, plain in _corpus_walk()
                if (visible - plain) & set(case.forbidden_tools)]
    assert surfaced == []


def test_routed_view_stays_small():
    # CORE is ~20; two small groups on top keep a turn near JaegerAI's 24.
    worst = max(len(_visible(set(route(c.prompt)))) for c in CASES)
    assert worst <= 32, worst


# ── wiring: the loop routes before the first model call ──────────────


class _OneReply(ProviderAdapter):
    name = "one-reply"

    def __init__(self):
        self.tools: list[str] = []
        self.user_text = ""

    def format_messages(self, messages, tools, system):  # noqa: ARG002
        self.tools = [getattr(t, "name", "") for t in tools]
        self.user_text = messages[-1]["content"]
        return messages

    def call(self, formatted, interrupt_event, **kwargs):  # noqa: ARG002
        return {"role": "assistant", "content": "ok"}

    def parse_response(self, raw):
        return raw

    def supports(self, feature):  # noqa: ARG002
        return False


@pytest.mark.parametrize("mode,weather_shown", [("1", False), ("route", True)])
def test_the_turn_opens_the_routed_toolset(monkeypatch, mode, weather_shown):
    from pydantic import BaseModel

    class _No(BaseModel):
        pass

    monkeypatch.setenv("JAEGER_TOOLSET_SCOPING", mode)
    monkeypatch.delenv("JAEGER_FULL_TOOLS", raising=False)
    toolset_scoping.reset_toolsets()
    monkeypatch.setattr(tool_registry, "_registry", {})   # restored after the test
    for name in ("get_time", "load_tools", "get_weather", "delete_file"):
        register_tool(name, name, _No)(lambda: {})
    adapter = _OneReply()
    agent = JaegerAgent(adapter=adapter)
    agent.run_turn("what's the weather in Oslo?")
    assert ("get_weather" in adapter.tools) is weather_shown
    assert {"get_time", "load_tools"} <= set(adapter.tools)
    assert "delete_file" not in adapter.tools
    # The hidden groups are named so the model knows to load them,
    # and the note never reaches the saved transcript.
    assert ("files(1)" in adapter.user_text) is weather_shown
    assert agent.messages[0]["content"] == "what's the weather in Oslo?"
    # A follow-up with no intent words keeps what the session opened.
    agent.run_turn("and in Tokyo?")
    assert ("get_weather" in adapter.tools) is weather_shown
