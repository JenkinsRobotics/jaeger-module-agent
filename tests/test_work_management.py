"""Existing board, primary queue, helper receipts and opt-in cadence integration."""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from jaeger_agent.background.board import Board
from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.ui.service import Operator, BusyError
from jaeger_agent.ui.routes.work import answer


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    op = Operator(tmp_path, background=False)
    yield op
    op.runtime = None
    op.close()


def ready(app):
    app.runtime = SimpleNamespace(helpers=None)
    app.status = "ready"


def goal(app, title="Research a component"):
    g = app.save_goal({"title": title, "status": "active"})
    app.cadence.enroll(g["id"], True)
    return g


def settle(app, status="completed", result="Read the source; write a comparison next."):
    kind, rid, text, cancel = app.jobs.get_nowait()
    app.store.task(rid, "operator", text, status, result)
    app.requests.pop(rid)
    return rid


def test_old_board_and_deepthink_are_visible_without_copying(tmp_path):
    memory = tmp_path / "memory"
    memory.mkdir()
    path = memory / "board.json"
    path.write_text(
        json.dumps({"cards": [{"id": "old", "title": "Existing idea", "column": "ready"}]})
    )
    (memory / "deep_think_queue.jsonl").write_text(
        json.dumps({"description": "Improve a skill", "approved": False}) + "\n"
    )
    app = Operator(tmp_path, background=False)
    try:
        cards = app.work_board.snapshot()
        assert {c["title"] for c in cards} == {"Existing idea", "Improve a skill"}
        assert next(c for c in cards if c["source"] == "deepthink")["column"] == "backlog"
        assert app.work_board.card("old").goal_id == ""
        assert not (memory / "deep_think_queue.jsonl").exists()
    finally:
        app.close()


def test_board_concurrent_instances_preserve_each_add(tmp_path):
    path = tmp_path / "board.json"
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda n: Board(path).add(str(n)), range(80)))
    assert len(Board(path).list()) == 80


def test_corrupt_board_is_never_overwritten(tmp_path):
    path = tmp_path / "board.json"
    path.write_text("broken document")
    with pytest.raises(ValueError, match="left unchanged"):
        Board(path).add("new")
    assert path.read_text() == "broken document"


def test_board_plan_assign_review_and_delete_keep_task_receipt(app):
    ready(app)
    card = app.work_board.save(
        {"title": "Research sources", "description": "Read workspace/notes.md"}
    )
    app.work_board.move(card["id"], "ready")
    assert not app.requests
    result = app.work_board.run(card["id"], app.session)
    task = app.store.task_by_id(result["request_id"])
    assert task["kind"] == "primary" and task["session"] == app.session
    assert "workspace/notes.md" in task["task"]
    for mutate in (
        lambda: app.work_board.move(card["id"], "done"),
        lambda: app.work_board.run(card["id"]),
        lambda: app.work_board.remove(card["id"]),
    ):
        with pytest.raises(BusyError):
            mutate()
    settle(app)
    saved = app.work_board.snapshot()[0]
    assert saved["review_required"] and saved["column"] == "blocked"
    app.work_board.move(card["id"], "done")
    assert not app.work_board.card(card["id"]).review_required
    app.work_board.remove(card["id"])
    assert app.store.task_by_id(task["id"])["status"] == "completed"


def test_board_failed_admission_leaves_card_unassigned(app):
    card = app.work_board.save({"title": "Later"})
    with pytest.raises(BusyError):
        app.work_board.run(card["id"])
    assert app.work_board.card(card["id"]).request_id == ""
    ready(app)
    with pytest.raises(BusyError):
        app.work_board.run(card["id"], "stale-chat")
    assert app.work_board.card(card["id"]).column == "backlog"


def test_restart_does_not_replay_card(app):
    ready(app)
    card = app.work_board.save({"title": "One action"})
    app.work_board.run(card["id"])
    app.store.recover_tasks()
    saved = app.work_board.snapshot()[0]
    assert saved["column"] == "blocked" and saved["review_required"]
    assert "not replayed" in saved["result"]


@pytest.mark.parametrize(
    "patch",
    [
        {"title": ""},
        {"title": "x" * 201},
        {"priority": "urgent"},
        {"due_at": float("nan")},
        {"goal_id": "missing"},
    ],
)
def test_invalid_board_edits_do_not_create_cards(app, patch):
    with pytest.raises(ValueError):
        app.work_board.save({"title": "valid", **patch})
    assert not app.work_board.snapshot()


def test_project_intake_records_sources_without_starting_agent(app):
    card = app.work_board.project(
        {
            "title": "Research episode",
            "sources": "workspace/outline.md\nhttps://example.com",
            "objective": "Compare sources",
        }
    )
    assert card["source"] == "project" and card["column"] == "ready"
    assert "workspace/outline.md" in card["description"]
    assert not app.requests


def test_proposals_require_human_approval_and_result_review(app):
    ready(app)
    card = app.work_board.proposal({"action": "add", "title": "Improve reader"})
    with pytest.raises(ValueError, match="Approve"):
        app.work_board.run(card["id"])
    with pytest.raises(ValueError):
        app.work_board.move(card["id"], "ready")
    app.work_board.proposal({"action": "approve", "id": card["id"]})
    assert not app.requests
    with pytest.raises(ValueError):
        app.work_board.proposal({"action": "complete", "id": card["id"]})
    app.work_board.run(card["id"])
    settle(app)
    app.work_board.snapshot()
    app.work_board.proposal({"action": "complete", "id": card["id"]})
    assert app.work_board.card(card["id"]).column == "done"


def test_model_board_tools_cannot_self_approve_proposals_or_complete_assigned_cards(app):
    from jaeger_agent.tools.board import board_move, board_delete

    proposal = app.work_board.proposal({"action": "add", "title": "Improve"})
    assert not board_move(proposal["id"], "ready")["ok"]
    assert not board_delete(proposal["id"])["ok"]
    card = app.work_board.save({"title": "Assigned"})
    app.work_board.board.update(card["id"], request_id="previous")
    assert not board_move(card["id"], "done")["ok"]


def test_active_helpers_remain_visible_beyond_history_limit(app):
    app.store.task("active", "robot", "Read source", "running", kind="helper")
    for n in range(120):
        app.store.task(str(n), "operator", "old", "completed")
    snapshot = app.work_snapshot()
    assert snapshot["helper_counts"]["running"] == 1
    assert any(t["id"] == "active" for t in snapshot["tasks"])


def test_helpers_keep_parent_and_goal_in_work_view(app):
    g = app.save_goal({"title": "Plan"})
    token = TASK_CONTEXT.set({"id": "parent", "session": app.session, "goal_id": g["id"]})
    try:
        app.store.task("child", app.session, "Read", "queued", kind="helper")
    finally:
        TASK_CONTEXT.reset(token)
    task = app.work_snapshot()["tasks"][0]
    assert task["parent_task"] == "parent" and task["goal_id"] == g["id"]


def test_cadence_requires_both_global_and_per_goal_opt_in(app):
    ready(app)
    app.save_goal({"title": "Existing active goal", "status": "active"})
    assert app.cadence.step(now=1000) is None
    app.cadence.store.configure({"enabled": True})
    assert app.cadence.step(now=1000) is None
    g = goal(app)
    queued = app.cadence.step(now=1000)
    assert app.store.task_by_id(queued["request_id"])["goal_id"] == g["id"]
    assert app.store.task_by_id(queued["request_id"])["kind"] == "primary"


@pytest.mark.parametrize(
    "blocker", ["microphone", "dictation", "helpers", "scene", "queued", "stopped"]
)
def test_cadence_defers_without_consuming_budget(app, blocker):
    ready(app)
    goal(app)
    app.cadence.store.configure({"enabled": True})
    if blocker == "microphone":
        app.microphone = object()
    if blocker == "dictation":
        app.dictation = SimpleNamespace(busy=True, cancel=lambda: None)
    if blocker == "helpers":
        app.runtime.helpers = SimpleNamespace(active={"x": 1})
    if blocker == "scene":
        app.engine = SimpleNamespace(scene_status={"waiting": True})
    if blocker == "queued":
        app.jobs.put(("turn", "dummy", "", None))
    if blocker == "stopped":
        app.status = "stopped"
    try:
        assert app.cadence.step(now=1000) is None
        assert not app.cadence.store.actions()
    finally:
        app.microphone = None
        app.engine = None
        while not app.jobs.empty():
            app.jobs.get_nowait()


def test_cadence_cooldown_hourly_budget_step_limit_and_prior_context(app):
    ready(app)
    g = goal(app)
    app.cadence.store.configure(
        {"enabled": True, "cooldown_s": 60, "max_actions_per_hour": 2, "steps_per_goal": 2}
    )
    app.cadence.step(now=1000)
    settle(app, result="Evidence from step one")
    assert app.cadence.step(now=1059) is None
    app.cadence.step(now=1060)
    assert "Evidence from step one" in app.store.tasks()[0]["task"]
    settle(app)
    snapshot = app.cadence.snapshot(now=1120)
    assert not snapshot["goals"][g["id"]]["enabled"]
    assert "Step limit" in snapshot["goals"][g["id"]]["reason"]
    app.cadence.enroll(g["id"], True)
    assert app.cadence.step(now=4599) is None
    assert app.cadence.step(now=4600)


def test_cadence_round_robins_and_pause_stops_future_work(app):
    ready(app)
    first = goal(app, "First")
    second = goal(app, "Second")
    app.cadence.store.configure({"enabled": True, "cooldown_s": 60})
    a = app.cadence.step(now=1000)
    settle(app)
    b = app.cadence.step(now=1060)
    settle(app)
    assert {app.store.task_by_id(r["request_id"])["goal_id"] for r in [a, b]} == {
        first["id"],
        second["id"],
    }
    app.cadence.store.configure({"enabled": False})
    assert app.cadence.step(now=2000) is None


@pytest.mark.parametrize("status", ["failed", "interrupted", "incomplete"])
def test_cadence_failure_requires_review_instead_of_retry(app, status):
    ready(app)
    g = goal(app)
    app.cadence.store.configure({"enabled": True, "cooldown_s": 60})
    app.cadence.step(now=1000)
    settle(app, status)
    assert app.cadence.step(now=2000) is None
    assert not app.cadence.store.goals()[g["id"]]["enabled"]
    assert status in app.cadence.store.goals()[g["id"]]["reason"]


def test_pausing_goal_cancels_queued_step_and_unenrolls(app):
    ready(app)
    g = goal(app)
    result = app.cadence.step(manual=True, now=1000)
    app.save_goal({"id": g["id"], "status": "paused"})
    assert app.requests[result["request_id"]].is_set()
    assert not app.cadence.store.goals()[g["id"]]["enabled"]


def test_cadence_failed_admission_does_not_use_budget(app, monkeypatch):
    ready(app)
    goal(app)

    def fail(*a, **kw):
        raise BusyError("full")

    monkeypatch.setattr(app, "work_on_goal", fail)
    with pytest.raises(BusyError):
        app.cadence.step(manual=True, now=1000)
    assert not app.cadence.store.actions()


def test_work_routes_reuse_operator_services(app):
    screen = SimpleNamespace(operator=app)
    status, card = answer(screen, "POST", "/api/work/cards/save", {"title": "From UI"})
    assert status == 200
    status, value = answer(screen, "GET", "/api/work/board", {})
    assert value["cards"][0]["id"] == card["id"]
    assert value["cadence"]["config"]["enabled"] is False
    status, config = answer(screen, "POST", "/api/work/cadence", {"enabled": True, "?": {}})
    assert status == 200 and config["enabled"] is True


def test_card_waits_for_asynchronous_helpers_before_review(app):
    ready(app)
    card = app.work_board.save({"title": "Research with a helper"})
    rid = app.work_board.run(card["id"])["request_id"]
    token = TASK_CONTEXT.set({"id": rid, "session": app.session})
    try:
        app.store.task("child", app.session, "Read source", "running", kind="helper")
    finally:
        TASK_CONTEXT.reset(token)
    settle(app)
    assert app.work_board.snapshot()[0]["column"] == "in_progress"
    with pytest.raises(BusyError):
        app.work_board.move(card["id"], "done")
    app.store.task("child", app.session, "Read source", "completed", "Evidence")
    assert app.work_board.snapshot()[0]["review_required"] is True


def test_stale_editor_cannot_erase_agent_notes(app):
    card = app.work_board.save({"title": "Shared card"})
    app.work_board.board.update(card["id"], notes="New evidence")
    with pytest.raises(BusyError, match="changed"):
        app.work_board.save({**card, "notes": "Stale"})
    assert app.work_board.card(card["id"]).notes == "New evidence"


def test_cadence_policy_and_receipts_survive_restart(tmp_path):
    app = Operator(tmp_path, background=False)
    ready(app)
    g = goal(app)
    app.cadence.store.configure({"enabled": True, "max_actions_per_hour": 1})
    app.cadence.step(now=1000)
    app.runtime = None
    app.close()
    restored = Operator(tmp_path, background=False)
    try:
        state = restored.cadence.snapshot(now=1001)
        assert state["config"]["enabled"] is True
        assert state["actions_last_hour"] == 1
        assert not state["goals"][g["id"]]["enabled"]
        assert "interrupted" in state["goals"][g["id"]]["reason"]
        assert restored.jobs.empty()
    finally:
        restored.close()


def test_primary_worker_executes_a_board_card_and_idle_goal(tmp_path, monkeypatch):
    import time
    from jaeger_agent import ProviderAdapter
    from jaeger_agent.core.runtime import DefaultAgentRuntime

    class Reply(ProviderAdapter):
        name = "work-test"

        def format_messages(self, messages, tools, system):
            return messages

        def call(self, formatted, interrupt_event, **kwargs):
            return {"role": "assistant", "content": "Here is the evidence to review."}

        def parse_response(self, raw):
            return raw

        def supports(self, feature):
            return False

    def wait(check):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if check():
                return
            time.sleep(0.02)
        assert check()

    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    app = Operator(
        tmp_path, runtime_factory=lambda **kw: DefaultAgentRuntime(adapter=Reply(), **kw)
    )
    app.settings.agent.tools_enabled = False
    app.settings.agent.helpers_enabled = False
    app.settings.voice.enabled = False
    try:
        app.start()
        wait(lambda: app.status == "ready")
        card = app.work_board.save({"title": "Review this"})
        rid = app.work_board.run(card["id"])["request_id"]
        wait(lambda: rid not in app.requests)
        assert app.work_board.snapshot()[0]["review_required"]
        g = goal(app)
        app.cadence.store.configure({"enabled": True, "steps_per_goal": 1})
        wait(lambda: bool(app.cadence.store.actions()) and not app.requests)
        assert app.cadence.snapshot()["goals"][g["id"]]["steps"] == 1
        assert not app.cadence.snapshot()["goals"][g["id"]]["enabled"]
        assert app.store.history(app.session)[-1]["answer"] == "Here is the evidence to review."
        automatic = app.work_board.save({"title": "Approved idle work", "auto_run": True})
        app.work_board.move(automatic['id'], 'ready')
        app.cadence.store.configure({'dispatch_ready': True})
        wait(lambda: bool(app.work_board.card(automatic['id']).request_id) and not app.requests)
        card = app.work_board.card(automatic['id'])
        receipt = app.store.task_by_id(card.request_id)
        assert receipt['status'] == 'completed' and receipt['work_source'] == 'board-auto'
        assert receipt['started_at'] <= receipt['finished_at']
        assert app.store.history(app.session)[-1]['request_id'] == card.request_id
        # Display seconds are rounded; a deterministic provider can finish in milliseconds.
        assert app.work_metrics.snapshot()['performance'] > 0
        app.stop()
        assert not app.cadence.store.config()["enabled"]
    finally:
        app.close()
