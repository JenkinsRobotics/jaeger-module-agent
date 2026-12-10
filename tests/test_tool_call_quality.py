"""Tool-call quality: argument repair, self-correctable errors, recovered
plain-text calls, cache-friendly pruning, halt reasons that say why."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from jaeger_agent import JaegerAgent, ProviderAdapter, clear_registry, register_tool
from jaeger_agent.loop.arg_repair import repair_tool_args


class _Scripted(ProviderAdapter):
    name = "scripted"

    def __init__(self, script):
        self._script = list(script)

    def format_messages(self, messages, tools, system):  # noqa: ARG002
        return {}

    def call(self, formatted, interrupt_event, **kwargs):  # noqa: ARG002
        return self._script.pop(0)

    def parse_response(self, raw):
        return raw

    def supports(self, feature):  # noqa: ARG002
        return False


class _ReadArgs(BaseModel):
    path: str
    limit: int = 10


class _NoteArgs(BaseModel):
    note: str


@pytest.fixture(autouse=True)
def _isolate_registry():
    clear_registry()
    yield
    clear_registry()


def _call(name, args):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "name": name, "arguments": args}]}


def _tool_row(agent):
    return next(m for m in agent.messages if m["role"] == "tool")["content"]


# ── argument repair ────────────────────────────────────────────────

_SCHEMA = _ReadArgs.model_json_schema()


def test_alias_maps_onto_a_declared_parameter_only_when_it_is_absent():
    assert repair_tool_args({"file_path": "a.txt"}, _SCHEMA) == {"path": "a.txt"}
    assert repair_tool_args({"path": "a", "file_path": "b"}, _SCHEMA) == {"path": "a", "file_path": "b"}
    assert repair_tool_args({"q": "x"}, _SCHEMA) == {"q": "x"}  # no 'query' declared


def test_wrapped_and_lone_value_arguments_are_unwrapped():
    assert repair_tool_args({"arguments": {"parameters": {"path": "a"}}}, _SCHEMA) == {"path": "a"}
    assert repair_tool_args({"params": '{"path": "a"}'}, _SCHEMA) == {"path": "a"}
    assert repair_tool_args({"value": "a.txt"}, _SCHEMA) == {"path": "a.txt"}


def test_structured_value_becomes_json_when_the_schema_wants_a_string():
    assert repair_tool_args({"note": {"a": 1}}, _NoteArgs.model_json_schema()) == {"note": '{"a": 1}'}


def test_repaired_call_dispatches():
    got = []

    @register_tool("read_file", "Read.", _ReadArgs)
    def _read(path: str, limit: int = 10):
        got.append(path)
        return {"ok": True}

    agent = JaegerAgent(adapter=_Scripted([
        _call("read_file", {"arguments": {"file_path": "notes.md"}}),
        {"role": "assistant", "content": "done"},
    ]))
    assert agent.run_turn("read it") == "done"
    assert got == ["notes.md"]


# ── errors the model can fix itself from ───────────────────────────


def test_unknown_tool_suggests_close_registered_names():
    @register_tool("read_file", "Read.", _ReadArgs)
    def _read(path: str, limit: int = 10):
        return {"ok": True}

    agent = JaegerAgent(adapter=_Scripted([
        _call("read_files_now", {"path": "a"}),
        {"role": "assistant", "content": "ok"},
    ]))
    agent.run_turn("read")
    assert "Did you mean one of: read_file" in _tool_row(agent)


def test_missing_required_argument_names_it_and_the_accepted_ones():
    @register_tool("read_file", "Read.", _ReadArgs)
    def _read(path: str, limit: int = 10):
        return {"ok": True}

    agent = JaegerAgent(adapter=_Scripted([
        _call("read_file", {"limit": 3}),
        {"role": "assistant", "content": "ok"},
    ]))
    agent.run_turn("read")
    row = _tool_row(agent)
    assert "missing required argument(s) for read_file: path" in row
    assert "Accepted arguments: path, limit" in row


# ── prompt cache: prune stale results only under pressure ──────────


@pytest.mark.parametrize("ctx_window, pruned", [(65_536, False), (13_000, True)])
def test_stale_results_are_pruned_only_past_65_percent_of_the_window(tmp_path, ctx_window, pruned):
    from jaeger_agent.util.context_guard import ContextBudget, ContextGuard
    guard = ContextGuard(ContextBudget(
        ctx_window=ctx_window, artifact_dir=tmp_path, prune_stale_results=True))
    agent = JaegerAgent(adapter=_Scripted([{"role": "assistant", "content": "ok"}]),
                        context_guard=guard)
    agent.messages = [{"role": "tool", "name": "read", "tool_call_id": str(i),
                       "content": str(i) * 4000} for i in range(7)]
    agent.run_turn("go on")
    first = next(m for m in agent.messages if m.get("tool_call_id") == "0")
    assert ("[earlier tool output:" in first["content"]) is pruned


# ── halt reasons say what went wrong ───────────────────────────────


def test_halt_reason_carries_the_last_error():
    from jaeger_agent.loop.loop_backstop import MAX_IDENTICAL_CALLS, MAX_SEMANTIC_FAILURES, loop_halt_reason
    failing = {"write_file|/x|permission denied": MAX_SEMANTIC_FAILURES}
    assert loop_halt_reason(2, {}, failing).endswith(": permission denied")
    identical = loop_halt_reason(4, {"foo|{}": MAX_IDENTICAL_CALLS}, {"foo||boom": 1})
    assert identical.endswith("; last error: foo: boom")
    assert loop_halt_reason(4, {"foo|{}": MAX_IDENTICAL_CALLS}, {}).endswith("4 times")
