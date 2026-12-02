"""Unified sources, opt-in dispatch and measured utilization stay consistent."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.core.host_services import use_services
from jaeger_agent.memory import sqlite_store
from jaeger_agent.ui import preferences, schedules
from jaeger_agent.ui.service import Operator


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    operator = Operator(tmp_path, background=False)
    yield operator
    operator.runtime = None
    operator.close()


def ready(app):
    app.status = "ready"
    app.runtime = SimpleNamespace(helpers=None, interrupt=lambda **_: None)


def settle(app):
    _, rid, text, _ = app.jobs.get_nowait()
    app.store.task(rid, "operator", text, "completed", "Finished")
    app.requests.pop(rid)
    return rid


def test_shared_view_keeps_sources_and_does_not_duplicate_linked_runs(app):
    ready(app)
    goal = app.save_goal({"title": "Find sources", "status": "active"})
    card = app.work_board.save({"title": "Read source", "goal_id": goal["id"]})
    assigned = app.work_board.run(card["id"])
    app.store.task("chat", "operator", "Chat task", "queued", kind="primary")
    token = TASK_CONTEXT.set(app.store.task_by_id(assigned["request_id"]))
    try:
        app.store.task("helper", "helper-session", "Check source", "running")
    finally:
        TASK_CONTEXT.reset(token)
    app.work_board.proposal({"action": "add", "title": "Review a skill"})
    schedules.save(
        {
            "name": "weekly",
            "prompt": "Review skills",
            "at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        }
    )
    rows = app.work_index.snapshot()
    assert {"board", "chat", "helpers", "deepthink", "goals", "scheduled"} <= {
        r["category"] for r in rows
    }
    assert sum(r["request_id"] == assigned["request_id"] for r in rows) == 1
    helper = next(r for r in rows if r["id"] == "task:helper")
    assert (
        helper["goal_id"] == goal["id"]
        and helper["receipt"]["parent_task"] == assigned["request_id"]
    )
    assert len(app.work_board.board.list()) == 2  # No synthetic copies in the canonical board.


def test_agent_can_read_shared_work_through_existing_board_tool(app):
    from jaeger_agent.tools.board import board_view

    app.save_goal({"title": "Shared objective"})
    with use_services({"work_overview": app.work_index.overview}):
        overview = board_view()["shared_work"]
    assert any(row["title"] == "Shared objective" for row in overview["items"])
    ready(app)
    card = app.work_board.save({"title": "Review result"})
    app.work_board.run(card["id"])
    settle(app)
    with use_services({"work_overview": app.work_index.overview}):
        result = board_view()
    assert result["cards"][0]["column"] == "blocked"
    assert (
        next(row for row in result["shared_work"]["items"] if row["id"] == card["id"])["column"]
        == "blocked"
    )


def test_dispatch_requires_global_and_card_opt_in_and_holds_results(app):
    ready(app)
    card = app.work_board.save({"title": "Approved task"})
    app.work_board.move(card["id"], "ready")
    assert app.dispatcher.tick() is None
    app.cadence.store.configure({"dispatch_ready": True})
    assert app.dispatcher.tick() is None
    app.work_board.save({"id": card["id"], "auto_run": True})
    result = app.dispatcher.tick()
    assert result and app.store.task_by_id(result["request_id"])["work_id"] == card["id"]
    assert app.dispatcher.tick() is None
    settle(app)
    app.work_board.reconcile()
    assert app.work_board.card(card["id"]).column == "blocked"
    assert app.dispatcher.tick() is None


def test_paused_goal_blocks_card_and_deepthink_pickup(app):
    ready(app)
    goal = app.save_goal({"title": "Paused", "status": "paused"})
    card = app.work_board.save({"title": "Wait", "auto_run": True, "goal_id": goal["id"]})
    app.work_board.move(card["id"], "ready")
    app.cadence.store.configure({"dispatch_ready": True})
    proposal = app.work_board.proposal({"action": "add", "title": "Improve skill"})
    app.work_board.proposal({"id": proposal["id"], "action": "approve"})
    app.work_board.board.update(proposal["id"], goal_id=goal["id"])
    app.settings.deepthink.enabled = True
    assert app.dispatcher.tick() is None
    with pytest.raises(ValueError, match="Resume"):
        app.deepthink.enqueue(proposal["id"])


def test_idle_lanes_rotate_and_one_broken_lane_does_not_starve_others(app, monkeypatch):
    ready(app)
    seen = []

    def lane(name):
        def call():
            seen.append(name)
            return {"request_id": name}

        return call

    monkeypatch.setattr(schedules, "tick", lambda _: lane("schedule")())
    app.cadence.step = lane("goal")
    app.deepthink.tick = lane("deepthink")
    app.dispatcher.ready_cards = lane("card")
    for _ in range(5):
        app.dispatcher.tick()
    assert seen == ["schedule", "goal", "deepthink", "card", "schedule"]
    app.cadence.step = lambda: (_ for _ in ()).throw(ValueError("Invalid goal"))
    assert app.dispatcher.tick() == {"request_id": "deepthink"}
    assert app.dispatcher.error == "Invalid goal"


def test_stop_pauses_every_automatic_work_source(app):
    ready(app)
    app.settings.automation.enabled = app.settings.deepthink.enabled = True
    app.cadence.store.configure({"enabled": True, "dispatch_ready": True})
    app.stop()
    assert not app.settings.automation.enabled and not app.settings.deepthink.enabled
    assert (
        not app.cadence.store.config()["enabled"]
        and not app.cadence.store.config()["dispatch_ready"]
    )


def test_utilization_math_excludes_unobserved_gaps_and_helper_double_count(app, monkeypatch):
    app.work_metrics.sample(100)
    ready(app)
    app.work_metrics.sample(110)  # 10 unavailable
    app.work_metrics.sample(120)  # 10 available idle
    app.status = "working"
    monkeypatch.setattr("jaeger_agent.core.runtime_store.time.time", lambda: 120)
    app.store.task("good", "operator", "Work", "running")
    app.current_request = "good"
    app.work_metrics.sample(120)
    app.work_metrics.sample(130)  # 10 productive
    monkeypatch.setattr("jaeger_agent.core.runtime_store.time.time", lambda: 130)
    app.store.task("good", "operator", "Work", "completed")
    app.store.task("bad", "operator", "Failed", "failed")
    app.store.task("helper", "worker", "Subtask", "completed", kind="helper")
    metrics = app.work_metrics.snapshot(now=130)
    assert metrics["observed_s"] == 30 and metrics["finished"] == 2
    assert metrics["availability"] == pytest.approx(2 / 3)
    assert metrics["performance"] == 0.5 and metrics["quality"] == 0.5
    assert metrics["oee"] == pytest.approx(1 / 6)
    app.work_metrics.sample(250)  # Sleep/closed application is not fabricated uptime.
    assert app.work_metrics.snapshot(now=250)["observed_s"] == 30
    app.work_metrics.review("good", False)
    assert app.work_metrics.snapshot(now=250)["quality"] == 0


def test_new_metrics_are_unknown_and_old_records_do_not_invent_timing(app):
    data = app.work_metrics.snapshot()
    assert data["oee"] is data["availability"] is data["quality"] is None
    with app.store._lock, app.store.db:
        app.store.db.execute(
            "INSERT INTO tasks(id,parent,task,status,created,updated) VALUES ('legacy','operator','Old','completed',1,1)"
        )
    assert app.store.task_by_id("legacy")["started_at"] is None
    assert app.work_metrics.snapshot()["finished"] == 0


def test_chat_preference_is_hot_and_turn_links_use_ids_not_duplicate_text(app):
    ready(app)
    runtime = app.runtime
    result = preferences.patch(app, {"changes": {"app": {"show_chat_activity": True}}})
    assert result["settings"]["app"]["show_chat_activity"] and app.runtime is runtime
    for rid in ("first", "second"):
        token = TASK_CONTEXT.set({"id": rid})
        try:
            app.store.record("robot", "same message", "answer", "completed")
        finally:
            TASK_CONTEXT.reset(token)
    assert [row["request_id"] for row in app.store.history("robot")] == ["first", "second"]


def test_schedule_dispatch_links_definition_to_execution(app):
    ready(app)
    app.settings.automation.enabled = True
    schedules.save({"name": "skill-review", "prompt": "Review skills", "cron": "0 9 * * 1"})
    with sqlite_store.writer() as db:
        db.execute("UPDATE schedules SET next_fire_at='2020-01-01T00:00:00+00:00'")
    result = app.dispatcher.tick()
    receipt = app.store.task_by_id(result["request_id"])
    assert receipt["work_id"] == "skill-review" and receipt["work_source"] == "schedule"
    row = next(r for r in app.work_index.snapshot() if r["id"] == "schedule:skill-review")
    assert row["column"] == "ready" and row["receipt"]["id"] == result["request_id"]


def test_subsecond_work_is_counted_and_closed_metrics_ignore_late_callbacks(app):
    ready(app)
    app.work_metrics.sample(100)
    app.status = "working"
    app.work_metrics.sample(100.1)
    app.status = "ready"
    app.work_metrics.sample(100.4)
    assert app.work_metrics.snapshot(now=100.4)["productive_s"] == 0.3
    app.work_metrics.close()
    app.work_metrics.sample()
    app.work_metrics.close()


def test_voice_link_does_not_attach_a_previous_reply(app):
    app.store.record("robot", "Old", "Old reply", "completed")
    app.store.task("voice-test", "operator", "Hello", "running", kind="voice", session="robot")
    app.store.link_voice_turn("robot", "voice-test")
    assert app.store.history("robot")[0]["request_id"] == ""
    app.store.record("robot", "Hello", "New reply", "completed")
    app.store.link_voice_turn("robot", "voice-test")
    assert app.store.history("robot")[-1]["request_id"] == "voice-test"


def test_approval_wait_is_available_but_not_productive(app, monkeypatch):
    ready(app)
    app.status = "working"
    monkeypatch.setattr(app.approvals, "listing", lambda: [{"id": "pending"}])
    app.work_metrics.sample(100)
    app.work_metrics.sample(110)
    metrics = app.work_metrics.snapshot(now=110)
    assert metrics["available_s"] == 10 and metrics["productive_s"] == 0
    assert metrics["waiting"] == [{"reason": "Waiting for tool approval", "seconds": 10}]


def test_current_status_distinguishes_standby_queued_execution_and_human_wait(app, monkeypatch):
    from jaeger_agent.ui.work_status import current_work

    assert current_work(app)["label"] == "Offline"
    ready(app)
    assert current_work(app)["label"] == "Standing by"
    app.store.task("now", "operator", "Review the skill library", "queued")
    app.status = "working"  # A queued request is not yet executing.
    app.current_request = "now"
    assert current_work(app)["label"] == "Work queued"
    app.store.task("now", "operator", "", "running")
    state = current_work(app)
    assert state["label"] == "Working" and state["detail"] == "Review the skill library"
    assert state["queued"] == 0
    monkeypatch.setattr(app.approvals, "listing", lambda: [{"id": "approval"}])
    assert current_work(app)["label"] == "Waiting for approval"
    monkeypatch.setattr(app.approvals, "listing", lambda: [])
    app.store.task("now", "operator", "", "completed")
    app.status = "ready"
    app.store.task("helper-now", "helper-session", "Check the sources", "running", kind="helper")
    assert current_work(app)["label"] == "Sub-agents working"
    assert current_work(app)["helpers"] == 1
    app.engine = SimpleNamespace(scene_status={"waiting": True})
    assert current_work(app)["label"] == "Waiting for a cue"
    app.engine = None
