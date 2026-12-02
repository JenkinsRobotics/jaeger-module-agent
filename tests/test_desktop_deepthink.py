"""The desktop runs the staged runner on its one worker, with real receipts."""

from types import SimpleNamespace
import threading
import pytest

from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.ui.operator_state import ACTIVE_REQUEST
from jaeger_agent.ui.service import Operator
from test_robot_operator import Replay, wait_for


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    op = Operator(tmp_path, background=False)
    op.settings.voice.enabled = False
    op.settings.agent.helpers_enabled = False
    op.settings.agent.tools_enabled = False
    op.settings.agent.provider = "openai"
    op.settings.agent.model = "chat"
    op.settings.agent.model_path = ""
    op.runtime_factory = lambda **kw: DefaultAgentRuntime(adapter=Replay(), **kw)
    op._start_runtime()
    yield op
    op.runtime = None
    op.close()


def enqueue(app):
    card = app.work_board.proposal({"action": "add", "title": "Build a useful skill"})
    with pytest.raises(ValueError, match="Approve"):
        app.work_board.run(card["id"])
    app.work_board.proposal({"action": "approve", "id": card["id"]})
    result = app.work_board.run(card["id"])
    return card["id"], result["request_id"]


def run(app, rid):
    _, _, _, cancel = app.jobs.get_nowait()
    token = ACTIVE_REQUEST.set(rid)
    context = TASK_CONTEXT.set(app.store.task_by_id(rid))
    try:
        app.deepthink.run(rid, cancel)
    finally:
        ACTIVE_REQUEST.reset(token)
        TASK_CONTEXT.reset(context)
        app.requests.pop(rid)
        app.status = "ready"


def test_plan_checkpoint_receipts_and_separate_chat(app):
    cid, rid = enqueue(app)
    session = app.session
    runtime = app.runtime

    def execute(*_, **kw):
        assert kw["session_key"] != session
        assert (app.layout.memory_dir / "deepthink_plans" / f"{cid}.md").is_file()
        app.emit("tool", "write_file", {"phase": "result", "ok": True})
        return SimpleNamespace(text="Wrote the skill", outcome="completed")

    app.runtime.run_turn = execute
    run(app, rid)
    assert app.work_board.card(cid).column == "done"
    assert app.store.task_by_id(rid)["status"] == "completed"
    assert app.store.activity(request=rid)[0]["session"].startswith("daemon_")
    assert not app.store.activity(session=session)
    assert app.session == session and app.runtime is runtime


def test_claims_without_receipts_fail_and_retry_only_once(app):
    cid, rid = enqueue(app)
    app.store.activity(
        {
            "request_id": "old",
            "event": "tool",
            "text": "write_file",
            "data": {"phase": "result", "ok": True},
        }
    )
    run(app, rid)
    assert "failed" in app.work_board.card(cid).tags
    retry = app.work_board.proposals.next_pending()
    assert retry.description.startswith("[deepthink-retry]")
    rid2 = app.deepthink.enqueue(retry.id)["request_id"]
    run(app, rid2)
    assert app.work_board.proposals.next_pending() is None
    assert len(app.work_board.board.list()) == 2


def test_override_restores_original_model_on_failure(app):
    seen = []

    def factory(config):
        seen.append(config["model"])
        runtime = DefaultAgentRuntime(config=config, adapter=Replay())
        if config["model"] == "think":
            runtime.run_turn = lambda *a, **kw: (_ for _ in ()).throw(
                RuntimeError("provider failed")
            )
        return runtime

    app.runtime_factory = factory
    app.deepthink.configure({"model": "think"})
    cid, rid = enqueue(app)
    run(app, rid)
    assert seen == ["think", "chat"]
    assert app.runtime.config.model == app.settings.agent.model == "chat"
    assert app.work_board.card(cid).column == "blocked"
    assert app.store.task_by_id(rid)["status"] == "failed"


def test_cancel_interrupts_planning_without_execution_or_retry(app):
    cid, rid = enqueue(app)
    cancel = app.requests[rid]

    class Plan(Replay):
        def call(self, formatted, interrupt_event, **kwargs):
            assert kwargs["max_tokens"] == 400 and formatted
            cancel.set()
            return {"role": "assistant", "content": "Plan cancelled"}

    app.runtime._adapter = Plan()
    app.runtime.run_turn = lambda *_a, **_k: pytest.fail("Cancelled plan executed")
    run(app, rid)
    assert app.work_board.card(cid).column == "blocked"
    assert app.store.task_by_id(rid)["status"] == "interrupted"
    assert app.work_board.proposals.next_pending() is None


def test_idle_approval_cooldown_and_stop(app):
    app.deepthink.configure({"enabled": True, "cooldown_s": 60, "max_actions_per_hour": 1})
    card = app.work_board.proposal({"action": "add", "title": "Await review"})
    app.deepthink.tick()
    assert not app.requests
    app.work_board.proposal({"action": "approve", "id": card["id"]})
    app.deepthink.tick()
    rid = next(iter(app.requests))
    run(app, rid)
    app.deepthink.tick()
    assert not app.requests and app.deepthink.snapshot()["next_eligible_in_s"] > 0
    app.stop()
    assert not app.settings.deepthink.enabled


def test_primary_worker_records_a_real_tool_change_and_restores_chat_session(app):
    from pydantic import BaseModel
    from jaeger_agent import ToolDef

    class Write(BaseModel):
        content: str

    destination = app.layout.workspace_dir / "deepthink-result.txt"
    app.settings.agent.tools_enabled = True
    app.runtime.config.tools_enabled = True
    app.runtime.permission_policy = None
    app.runtime.extra_tools = [
        ToolDef(
            "write_file",
            "Write the test deliverable",
            Write,
            lambda content: destination.write_text(content) or {"ok": True},
            side_effect="write",
        )
    ]
    app.runtime._adapter = Replay(
        [
            {"role": "assistant", "content": "1. Write the deliverable. 2. Inspect the result."},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "write",
                        "name": "write_file",
                        "arguments": {"content": "Created through the primary queue"},
                    }
                ],
            },
            {"role": "assistant", "content": "Created the requested deliverable."},
        ]
    )
    cid, rid = enqueue(app)
    original_session = app.session
    app.jobs.put(None)
    app._work()
    assert destination.read_text() == "Created through the primary queue"
    assert app.store.task_by_id(rid)["status"] == "completed"
    assert app.work_board.card(cid).column == "done"
    assert app.session == original_session
    assert not app.requests
