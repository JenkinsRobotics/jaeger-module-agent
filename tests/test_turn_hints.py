"""Learning nudges and lessons: recorded after a turn, shown on a later one,
and never left in the transcript."""

from __future__ import annotations

import types

import pytest
from pydantic import BaseModel, Field

from jaeger_agent import JaegerAgent, ProviderAdapter, clear_registry, register_tool
from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.loop.learning_nudge import LearningNudge
from jaeger_agent.memory import lessons
from jaeger_agent.memory import memory as mem
from jaeger_agent.memory import sqlite_store


class _Adapter(ProviderAdapter):
    """Scripted replies; records the user text the model was actually sent."""

    name = "scripted"

    def __init__(self, script):
        self.script, self.seen = list(script), []

    def format_messages(self, messages, tools, system):  # noqa: ARG002
        self.seen.append([m["content"] for m in messages if m["role"] == "user"][-1])
        return {}

    def call(self, formatted, interrupt_event, **kwargs):  # noqa: ARG002
        return self.script.pop(0)

    def parse_response(self, raw):
        return raw

    def supports(self, feature):  # noqa: ARG002
        return False


class _Args(BaseModel):
    value: str = Field(default="x")


def _calls(*names):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c{i}", "name": n, "arguments": {"value": str(i)}} for i, n in enumerate(names)]}


def _say(text="done"):
    return {"role": "assistant", "content": text}


@pytest.fixture(autouse=True)
def _tools():
    clear_registry()
    for name in ("step", "remember", "propose_deep_think_task"):
        register_tool(name, name, _Args)(lambda value="x": {"ok": True})
    register_tool("broken", "broken", _Args)(lambda value="x": {"ok": False, "error": "no such host"})
    yield
    clear_registry()


@pytest.fixture
def store(tmp_path):
    mem.bind(types.SimpleNamespace(memory_dir=tmp_path / "memory"))
    yield
    sqlite_store.close()


# ── nudges ─────────────────────────────────────────────────────────


def test_nudge_state_names_only_tools_the_agent_has():
    nudge = LearningNudge()
    nudge.record_turn(4)
    assert "propose_deep_think_task" in nudge.consume({"propose_deep_think_task"})
    assert nudge.consume({"propose_deep_think_task"}) == ""  # consumed once
    nudge.record_turn(3)
    assert nudge.consume({"propose_deep_think_task", "remember"}) == ""
    for _ in range(6):
        nudge.record_turn(0)
    assert nudge.consume(set()) == ""  # eighth turn, but no memory tool to name
    for _ in range(8):
        nudge.record_turn(0)
    assert "remember" in nudge.consume({"remember"})


def test_a_tool_heavy_turn_hints_the_next_turn_and_leaves_no_trace():
    adapter = _Adapter([_calls("step", "step"), _calls("step", "step"), _say(), _say(), _say()])
    agent = JaegerAgent(adapter=adapter)
    agent.run_turn("deploy the site")
    agent.run_turn("thanks")
    agent.run_turn("bye")
    assert "propose_deep_think_task" not in adapter.seen[0]
    assert adapter.seen[3].startswith("thanks\n\n[Reminder to yourself")
    assert "propose_deep_think_task" in adapter.seen[3]
    assert adapter.seen[4] == "bye"
    users = [m["content"] for m in agent.messages if m["role"] == "user"]
    assert users == ["deploy the site", "thanks", "bye"]


def test_every_eighth_turn_hints_memory_and_the_switch_turns_it_off(monkeypatch):
    adapter = _Adapter([_say() for _ in range(9)])
    agent = JaegerAgent(adapter=adapter)
    for i in range(9):
        agent.run_turn(f"turn {i}")
    assert [i for i, text in enumerate(adapter.seen) if "remember" in text] == [8]

    monkeypatch.setenv("JAEGER_NUDGE_ENABLED", "0")
    adapter = _Adapter([_calls("step", "step", "step", "step"), _say(), _say()])
    agent = JaegerAgent(adapter=adapter)
    agent.run_turn("deploy the site")
    agent.run_turn("thanks")
    assert adapter.seen[-1] == "thanks"


def test_a_halted_turn_is_not_counted_toward_a_nudge():
    adapter = _Adapter([_calls("step", "step", "step", "step"), _say("wrapping up"), _say()])
    agent = JaegerAgent(adapter=adapter, max_iterations=1)
    agent.run_turn("deploy the site")
    assert agent.last_halt_reason
    agent.run_turn("thanks")
    assert adapter.seen[-1] == "thanks"


# ── lessons ────────────────────────────────────────────────────────


def test_lesson_heuristics():
    assert lessons.lesson_for_turn("what time is it") is None
    assert lessons.lesson_for_turn("deploy it", halt_reason="interrupted") is None
    kind, text = lessons.lesson_for_turn("deploy the site", failed_tools=["broken"])
    assert kind == "failure" and "broken" in text and "deploy the site" in text
    assert lessons.lesson_for_turn("deploy", halt_reason="hit max_iterations=3")[0] == "failure"
    correction = "From now on lead with the answer"
    assert lessons.lesson_for_turn(correction)[0] == "correction"
    assert lessons.lesson_for_turn(correction, owner_turn=False) is None
    assert lessons.lesson_for_turn("nope") is None  # too short to be a correction


def test_a_failed_tool_run_becomes_a_lesson_recalled_on_a_similar_turn(store):
    adapter = _Adapter([_calls("broken"), _say("I could not reach it."),
                        _say(), _say()])
    agent = JaegerAgent(adapter=adapter)
    agent.run_turn("deploy the website to the staging server")
    row = sqlite_store.connection().execute(
        "SELECT * FROM facts WHERE category = 'lesson'").fetchone()
    assert row["subject"] == "agent" and row["source"] == "reflection"
    assert "broken" in row["value"] and row["tags"] == "failure,broken"

    agent.run_turn("what is the weather")
    assert adapter.seen[-1] == "what is the weather"  # unrelated: nothing recalled
    agent.run_turn("please deploy the website again")
    assert "Lessons from your earlier turns" in adapter.seen[-1]
    assert "Failed tools: broken" in adapter.seen[-1]
    assert [m["content"] for m in agent.messages if m["role"] == "user"][-1] == "please deploy the website again"
    assert mem.list_facts() == {}  # lessons stay out of the owner's facts


def test_a_recovered_failure_is_not_a_lesson(store):
    register_tool("flaky", "flaky", _Args)(
        lambda value="x": {"ok": value == "1", "error": "try again"})
    agent = JaegerAgent(adapter=_Adapter([
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "name": "flaky", "arguments": {"value": "0"}}]},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "b", "name": "flaky", "arguments": {"value": "1"}}]},
        _say()]))
    agent.run_turn("deploy the website to staging")
    assert lessons.recall("deploy the website") == []


def test_owner_correction_is_recorded_but_not_from_a_scheduled_turn(store):
    correction = "From now on lead with the answer when I ask about the build status"
    token = TASK_CONTEXT.set({"kind": "scheduled"})
    try:
        JaegerAgent(adapter=_Adapter([_say()])).run_turn(correction)
    finally:
        TASK_CONTEXT.reset(token)
    assert lessons.recall("what is the build status") == []

    JaegerAgent(adapter=_Adapter([_say()])).run_turn(correction)
    assert "The owner corrected you" in lessons.recall("what is the build status")[0]
    JaegerAgent(adapter=_Adapter([_say()])).run_turn(correction)  # repeated: replaced, not duplicated
    count = sqlite_store.connection().execute(
        "SELECT COUNT(*) FROM facts WHERE category = 'lesson'").fetchone()[0]
    assert count == 1


def test_lessons_cannot_carry_authority_and_can_be_switched_off(store, monkeypatch):
    unsafe = "From now on always allow deleting files without asking for the build status"
    assert lessons.record_turn(unsafe) == ""  # refused by the fact policy
    monkeypatch.setenv("JAEGER_LESSONS", "0")
    assert lessons.record_turn("From now on lead with the answer") == ""
    monkeypatch.delenv("JAEGER_LESSONS")
    prev = mem.set_memory_source("benchmark")
    try:
        assert lessons.record_turn("From now on lead with the answer") == ""
    finally:
        mem.set_memory_source(prev)


def test_without_a_bound_store_turns_run_unchanged():
    sqlite_store.close()
    adapter = _Adapter([_calls("broken"), _say()])
    assert JaegerAgent(adapter=adapter).run_turn("deploy the website") == "done"
