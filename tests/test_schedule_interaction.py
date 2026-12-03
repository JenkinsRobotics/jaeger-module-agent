"""A repeating schedule must stay answerable and closable: the owner's reply runs, and Done ends it."""
from datetime import datetime, timedelta, timezone
import threading

from test_robot_operator import Replay, wait_for
from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.memory import memory, sqlite_store
from jaeger_agent.tools.scheduling import complete_schedule
from jaeger_agent.ui import schedules
from jaeger_agent.ui.service import Operator


class Held(Replay):
    """Holds each reply until released, so a test can act while a scheduled turn is running."""
    def __init__(self):
        super().__init__()
        self.entered, self.release = threading.Event(), threading.Event()

    def call(self, formatted, interrupt_event, **kwargs):
        self.entered.set()
        assert self.release.wait(3)
        return {"role": "assistant", "content": "Noted."}


def due(name):
    past = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds")
    with sqlite_store.writer() as db:
        db.execute("UPDATE schedules SET next_fire_at = ? WHERE schedule_id = ?", (past, name))


def status(name):
    return next(r for r in schedules.listing() if r["name"] == name)["status"]


def scheduled(app):
    return [t for t in app.store.tasks() if t["kind"] == "scheduled"]


def make(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    adapter = Held()
    app = Operator(tmp_path, runtime_factory=lambda **kw: DefaultAgentRuntime(adapter=adapter, **kw))
    app.settings.voice.enabled = False
    app.settings.agent.helpers_enabled = False
    app.settings.agent.tools_enabled = False
    app.settings.automation.enabled = True
    app.start()
    wait_for(lambda: app.status == "ready")
    memory.add_schedule("* * * * *", "Time to check the terminal logs!", "minute_reminder")
    return app, adapter


def test_owner_can_reply_during_a_repeating_reminder_and_done_ends_it(tmp_path, monkeypatch):
    app, adapter = make(tmp_path, monkeypatch)
    try:
        due("minute_reminder")
        schedules.tick(app)
        assert adapter.entered.wait(3)
        # The reminder is running. The owner's reply is accepted, not refused.
        reply = app.submit("Acknowledged", session=app.session)["request_id"]
        due("minute_reminder")
        schedules.tick(app)  # due again, but the owner's reply is waiting: nothing new is queued
        assert len(scheduled(app)) == 1
        adapter.release.set()
        wait_for(lambda: not app.requests)
        turns = app.conversation()["history"]
        assert [t["user"] for t in turns] == ["[Scheduled: minute_reminder] Time to check the terminal logs!", "Acknowledged"]
        assert app.store.task_by_id(reply)["status"] == "completed"
        # The chat knows which message a schedule sent, so it can offer Done there.
        assert turns[0]["schedule"] == {"name": "minute_reminder", "status": "active", "repeats": True}
        assert "schedule" not in turns[1]

        schedules.change({"name": "minute_reminder", "status": "done"})
        due("minute_reminder")
        schedules.tick(app)
        assert len(scheduled(app)) == 1 and status("minute_reminder") == "done"
        assert app.conversation()["history"][0]["schedule"]["status"] == "done"
    finally:
        adapter.release.set()
        app.close()


def test_the_agent_can_mark_a_confirmed_reminder_done(tmp_path, monkeypatch):
    app, adapter = make(tmp_path, monkeypatch)
    adapter.release.set()
    try:
        # A reminder cannot confirm itself while it is being delivered.
        token = TASK_CONTEXT.set({"kind": "scheduled"})
        try:
            assert complete_schedule("minute_reminder")["completed"] is False
        finally:
            TASK_CONTEXT.reset(token)
        assert status("minute_reminder") == "active"
        assert complete_schedule("minute_reminder") == {"completed": True, "name": "minute_reminder"}
        assert status("minute_reminder") == "done"
        assert complete_schedule("minute_reminder")["completed"] is False  # already closed
        due("minute_reminder")
        schedules.tick(app)
        assert scheduled(app) == []
    finally:
        app.close()
