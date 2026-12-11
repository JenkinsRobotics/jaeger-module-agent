"""Regression checks for desktop conversation deletion, voice handoff and work ownership."""

from types import SimpleNamespace
import json
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import pytest
from test_robot_operator import operator as operator, wait_for, Replay
from jaeger_agent.ui.service import Operator, BusyError
from jaeger_agent.ui.host import create_server
from jaeger_agent.core.helpers import BoundedHelpers
from jaeger_agent.core.runtime_store import RuntimeStore, TASK_CONTEXT
from jaeger_agent import JaegerAgent


def voice_stub(operator, switch):
    runtime = operator.runtime
    operator.engine = SimpleNamespace(
        extra_prompt="",
        config=SimpleNamespace(model_copy=lambda update: update),
        switch_session=switch,
        force_listen=lambda: None,
        close=runtime.close,
    )


@pytest.mark.parametrize("fail", [False, True])
def test_delete_active_voice_chat_waits_for_successful_switch(operator, fail):
    operator.start()
    wait_for(lambda: operator.status == "ready")
    old = operator.session
    operator.store.record(old, "Keep until switched", "answer", "completed")
    operator.store.activity({"session": old, "event": "assistant", "text": "private answer"})
    operator.runtime.agent_for(old)
    entered, proceed = threading.Event(), threading.Event()

    def switch(*_, **__):
        entered.set()
        assert proceed.wait(3)
        if fail:
            raise RuntimeError("switch failed")

    voice_stub(operator, switch)
    try:
        operator.delete_conversation(old)
        assert entered.wait(3)
        assert operator.session == old and operator.store.history(old)
        assert old in {c["id"] for c in operator.store.conversations()}
        with pytest.raises(BusyError):
            operator.delete_conversation(old)
    finally:
        proceed.set()
    wait_for(lambda: not operator.requests)
    if fail:
        assert operator.session == old and operator.store.history(old)
        assert operator.status == "error"
    else:
        assert operator.session != old and not operator.store.history(old)
        assert old not in operator.runtime._sessions
        assert not any(e.get("session") == old for e in operator.store.activity())
        assert operator.status == "ready"
        reopened = Operator(operator.root, background=False)
        try:
            assert old not in {c["id"] for c in reopened.store.conversations()}
            assert reopened.session == operator.session
        finally:
            reopened.close()


def test_dictation_borrows_node_adapter_and_blocks_runtime_changes(operator):
    reader = object()
    operator.engine = SimpleNamespace(node_stt=reader, stt=object())
    received = []
    operator.dictation.stop = lambda node, model: received.append(node) or "words"
    assert operator.dictate(False)["text"] == "words"
    assert received == [reader]
    operator.engine = None
    operator.settings.voice.enabled = False
    operator.settings.voice.microphone_enabled = True
    operator.dictation.start = lambda *_: None
    assert operator.dictate(True) == {"recording": True}
    operator.settings.voice.enabled = True
    with pytest.raises(ValueError, match="Voice mode"):
        operator.dictate(True)
    operator.dictation.processing = True
    try:
        with pytest.raises(BusyError, match="dictation"):
            operator.reset()
        with pytest.raises(BusyError, match="dictation"):
            operator.configure_chat({"voice": {"microphone_enabled": True}})
    finally:
        operator.dictation.processing = False


def test_goal_uses_primary_queue_persists_receipts_and_requires_explicit_completion(operator):
    operator.start()
    wait_for(lambda: operator.status == "ready")
    goal = operator.save_goal({"title": "Draft a plan", "description": "Save a reviewed plan."})
    result = operator.work_on_goal(goal["id"], "Take one step", operator.session)
    wait_for(lambda: not operator.requests)
    task = operator.store.task_by_id(result["request_id"])
    assert task["kind"] == "primary" and task["session"] == operator.session
    assert task["goal_id"] == goal["id"] and task["result"] == "hello"
    assert operator.store.goal(goal["id"])["status"] == "active"
    operator.save_goal({"id": goal["id"], "status": "completed"})
    with pytest.raises(ValueError, match="Reopen"):
        operator.work_on_goal(goal["id"])
    reopened = RuntimeStore(operator.layout.memory_dir / "runtime.sqlite3")
    try:
        assert reopened.goal(goal["id"])["status"] == "completed"
        assert reopened.task_by_id(task["id"])["result"] == "hello"
    finally:
        reopened.close()


def test_goal_pause_cancels_work_and_cannot_complete_while_running(operator):
    operator.status = "ready"
    # No worker consumes this queue: exercise queued cancellation deterministically.
    operator.jobs.put(None)
    operator.worker.join(3)
    goal = operator.save_goal({"title": "Pending work"})
    result = operator.work_on_goal(goal["id"])
    with pytest.raises(BusyError):
        operator.work_on_goal(goal["id"])
    with pytest.raises(BusyError):
        operator.save_goal({"id": goal["id"], "status": "completed"})
    operator.save_goal({"id": goal["id"], "status": "paused"})
    assert operator.requests[result["request_id"]].is_set()
    assert operator.store.goal(goal["id"])["status"] == "paused"


def test_helper_receipt_keeps_goal_and_parent_through_thread_handoff(tmp_path):
    store = RuntimeStore(tmp_path / "tasks.db")
    helpers = BoundedHelpers(store)
    primary = JaegerAgent(adapter=Replay(), tools=[])
    context = TASK_CONTEXT.set({"id": "primary-task", "session": "robot", "goal_id": "goal"})
    try:
        result = helpers.spawn("robot", primary, "Read the context")
        task = store.task_by_id(result["id"])
        assert (task["kind"], task["parent_task"], task["goal_id"], task["session"]) == (
            "helper",
            "primary-task",
            "goal",
            "robot",
        )
        assert task["status"] == "completed"
    finally:
        TASK_CONTEXT.reset(context)
        helpers.close()
        store.close()


@pytest.mark.parametrize(
    "path",
    [
        "/api/conversation/update",
        "/api/conversation/delete",
        "/api/avatar/view",
        "/api/avatar/act",
        "/api/dictate/start",
        "/api/dictate/stop",
        "/api/dictate/cancel",
        "/api/workspace/file",
        "/api/workspace/goals",
        "/api/workspace/goals/run",
        "/api/workspace/run",
    ],
)
def test_new_mutations_reject_foreign_origins_before_dispatch(operator, path):
    server = create_server(operator, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}{path}",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-Jaeger-Request": "1",
                "Origin": "https://hostile.example",
            },
        )
        with pytest.raises(HTTPError) as error:
            urlopen(request)
        assert error.value.code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_old_active_goal_is_not_hidden_by_recent_task_limit(operator):
    goal = operator.save_goal({"title": "Slow helper"})
    operator.store.task("old-active", "robot", "Still working", "running", goal_id=goal["id"])
    for i in range(101):
        operator.store.task(f"new-{i}", "operator", "Finished", "completed")
    assert len(operator.store.tasks()) == 100
    with pytest.raises(BusyError):
        operator.save_goal({"id": goal["id"], "status": "completed"})


def test_avatar_action_route_uses_public_act_protocol(operator):
    calls = []
    operator.avatar.control = lambda op, value=None: calls.append((op, value)) or {"ok": True}
    server = create_server(operator, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/avatar/act",
            data=json.dumps({"op": "action", "value": "nod"}).encode(),
            headers={"Content-Type": "application/json", "X-Jaeger-Request": "1"},
        )
        with urlopen(request) as response:
            assert json.load(response)["ok"]
        assert calls == [("act", "nod")]
        def post(body):
            request = Request(f"http://127.0.0.1:{server.server_port}/api/avatar/act", data=json.dumps(body).encode(),
                              headers={"Content-Type": "application/json", "X-Jaeger-Request": "1"})
            try:
                with urlopen(request) as response:
                    return response.status
            except HTTPError as error:
                return error.code
        assert post({"op": "gaze", "value": [0.5, -1]}) == 200 and calls[-1] == ("gaze", [0.5, -1])
        assert post({"op": "gaze", "value": [2, 0]}) >= 400 and len(calls) == 2
    finally:
        server.shutdown()
        server.server_close()
