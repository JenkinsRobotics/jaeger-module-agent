"""Turn convergence — edit→run, requested files and stall warnings.
Model-free: a scripted adapter drives the real loop over fake tools."""

from __future__ import annotations

from pydantic import BaseModel

from jaeger_agent.adapters.base import ProviderAdapter
from jaeger_agent.loop.convergence import TurnConvergence, requested_files
from jaeger_agent.loop.jaeger_agent import JaegerAgent
from jaeger_os.core.tools.tool_schema import ToolDef


class _Script(ProviderAdapter):
    name = "scripted"

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen: list[list] = []

    def format_messages(self, messages, tools, system):  # noqa: ARG002
        self.seen.append([dict(m) for m in messages])
        return messages

    def call(self, formatted, interrupt_event, **kwargs):  # noqa: ARG002
        return self.replies.pop(0)

    def parse_response(self, raw):
        return raw

    def supports(self, feature):  # noqa: ARG002
        return False


class _Args(BaseModel):
    path: str = ""
    content: str = ""
    command: str = ""
    code: str = ""


def _tool(name, side_effect="", result=None):
    return ToolDef(name, "fixture", _Args,
                   lambda **_: result if result is not None else {"ok": True},
                   side_effect=side_effect)


def _call(name, **args):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": name, "name": name, "arguments": args}]}


def _say(text):
    return {"role": "assistant", "content": text}


def _agent(replies, *tools):
    tools = tools or (_tool("write_file"), _tool("execute_code"),
                      _tool("read_file", "read"))
    return JaegerAgent(adapter=_Script(replies), tools=list(tools))


def _nudges(agent):
    return [m["content"] for ms in agent.primary_adapter.seen for m in ms
            if m.get("role") == "user" and "SYSTEM NUDGE" in str(m["content"])]


# ── requested files ────────────────────────────────────────────────


def test_requested_files_needs_a_creation_verb_that_owns_the_name():
    assert requested_files("Create todo.txt with 'buy milk'") == ["todo.txt"]
    assert requested_files("make a file called bench.txt") == ["bench.txt"]
    assert requested_files("save the result to math.txt") == ["math.txt"]
    assert requested_files("Save that to a file at /tmp/w.txt") == ["w.txt"]
    assert requested_files("read notes.txt and summarise it") == []
    assert requested_files("write a function that parses data.csv") == []
    assert requested_files("what's the weather?") == []


def test_missing_requested_file_nudges_once_then_accepts():
    agent = _agent([_say("Done."), _say("Sorry, I did not create it.")])
    out = agent.run_turn("create notes.txt with hello")
    assert out == "Sorry, I did not create it."
    assert len(_nudges(agent)) == 1 and "notes.txt" in _nudges(agent)[0]
    assert all("SYSTEM NUDGE" not in str(m.get("content")) for m in agent.messages)


def test_written_requested_file_finishes_without_nudge():
    agent = _agent([_call("write_file", path="skills/notes.txt", content="hi"),
                    _say("Saved notes.txt.")])
    assert agent.run_turn("create notes.txt with hi") == "Saved notes.txt."
    assert _nudges(agent) == []


# ── edit → run ─────────────────────────────────────────────────────


def test_untested_code_edit_gets_one_run_nudge():
    agent = _agent([_call("write_file", path="skills/fib.py", content="x"),
                    _say("Wrote it."),
                    _call("execute_code", code="import fib"),
                    _say("Wrote and ran it.")])
    assert agent.run_turn("fix the fib script") == "Wrote and ran it."
    nudges = _nudges(agent)
    assert len(nudges) == 1 and "fib.py" in nudges[0]


def test_code_edit_followed_by_a_run_is_not_nudged():
    agent = _agent([_call("write_file", path="skills/fib.py", content="x"),
                    _call("execute_code", code="import fib"),
                    _say("Works.")])
    assert agent.run_turn("fix the fib script") == "Works."
    assert _nudges(agent) == []


def test_no_run_tool_means_no_run_nudge():
    agent = _agent([_call("write_file", path="skills/a.py", content="x"),
                    _say("Done.")], _tool("write_file"))
    assert agent.run_turn("fix a") == "Done."
    assert _nudges(agent) == []


def test_plain_chat_answer_is_never_nudged():
    agent = _agent([_say("Hello there.")])
    assert agent.run_turn("hi") == "Hello there."
    assert agent.primary_adapter.replies == []


def test_text_file_edit_needs_no_run():
    agent = _agent([_call("write_file", path="skills/todo.txt", content="x"),
                    _say("Done.")])
    assert agent.run_turn("note that down") == "Done."
    assert _nudges(agent) == []


# ── stall warnings (in-band, once) ─────────────────────────────────


def test_read_stall_warns_once_at_the_threshold():
    c = TurnConvergence()
    out = [c.record("read_file", {"path": f"f{i}"}, True, is_read=True)
           for i in range(12)]
    assert [i for i, w in enumerate(out) if w] == [7]


def test_untested_edits_and_shell_failures_warn_once():
    c = TurnConvergence()
    edits = [c.record("patch", {"path": "a.py"}, True) for _ in range(4)]
    assert [bool(w) for w in edits] == [False, False, True, False]
    fails = [c.record("terminal", {"command": f"make {i}"}, False) for i in range(4)]
    assert [bool(w) for w in fails] == [False, False, True, False]


def test_stall_warning_rides_on_the_tool_result():
    reads = [_call("read_file", path=f"f{i}") for i in range(8)]
    agent = _agent([*reads, _say("Here is what I found.")])
    agent.run_turn("look around")
    tool_msgs = [m for m in agent.messages if m.get("role") == "tool"]
    assert "convergence warning" in tool_msgs[-1]["content"]
    assert all("convergence warning" not in m["content"] for m in tool_msgs[:-1])


# ── shell polling ──────────────────────────────────────────────────


def test_varied_status_checks_warn_at_three_and_halt_at_five():
    c = TurnConvergence()
    cmds = ["ls out/", "tail -5 log", "ps aux", "ssh box 'cat /tmp/s'", "tail -20 log"]
    warns = [c.record("terminal", {"command": x}, True) for x in cmds]
    assert [bool(w) for w in warns] == [False, False, True, False, False]
    assert "pending_background" in warns[2]
    assert "5 status-check" in c.halt_reason()


def test_real_work_or_searching_resets_the_poll_streak():
    c = TurnConvergence()
    for cmd in ["ls", "tail log", "make build", "grep -r x .", "ls", "ps"]:
        c.record("terminal", {"command": cmd}, True)
    assert c.polls == 2 and c.halt_reason() is None
    c.record("write_file", {"path": "notes.txt"}, True)
    assert c.polls == 0


def test_checking_your_own_edit_is_not_polling():
    c = TurnConvergence()
    c.record("write_file", {"path": "a.py"}, True)
    for _ in range(5):
        c.record("terminal", {"command": "cat a.py"}, True)
    assert c.halt_reason() is None


def test_polling_loop_halts_the_turn():
    polls = [_call("terminal", command=f"tail -{n} job.log") for n in range(1, 9)]
    agent = _agent([*polls, _say("unreachable")], _tool("terminal", "write"))
    agent.run_turn("is the job done yet?")
    assert "status-check" in (agent.last_halt_reason or "")
    assert len([m for m in agent.messages if m.get("role") == "tool"]) == 5


# ── plan mode ──────────────────────────────────────────────────────


def test_plan_mode_refuses_mutating_tools_and_allows_reads():
    ran: list[str] = []

    def mark(name, side_effect):
        return ToolDef(name, "fixture", _Args,
                       lambda **_: ran.append(name) or {"ok": True},
                       side_effect=side_effect)

    agent = _agent([_call("read_file", path="a.txt"),
                    _call("write_file", path="a.txt", content="x"),
                    _call("speak"),
                    _say("Plan: 1. edit a.txt 2. tell you.")],
                   mark("read_file", "read"), mark("write_file", ""),
                   mark("speak", "hardware"))
    agent.plan_mode = True
    out = agent.run_turn("how would you change a.txt?")
    assert out == "Plan: 1. edit a.txt 2. tell you."   # no failed-write footer
    assert ran == ["read_file"]
    refused = [m["content"] for m in agent.messages
               if m.get("role") == "tool" and "plan mode is on" in m["content"]]
    assert len(refused) == 2 and "present a step-by-step plan" in refused[0]


def test_plan_mode_is_off_by_default():
    agent = _agent([_call("write_file", path="a.txt", content="x"), _say("Done.")])
    assert agent.plan_mode is False
    agent.run_turn("write it")
    assert all("plan mode" not in str(m.get("content")) for m in agent.messages)
