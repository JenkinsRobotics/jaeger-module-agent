"""Navigation's new controls use existing runtime services and reject stale or foreign writes."""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
import threading
from types import SimpleNamespace
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import pytest
from test_robot_operator import operator as _operator, wait_for
from jaeger_agent.ui import preferences, schedules
from jaeger_agent.ui.host import create_server
from jaeger_agent.ui.settings import Settings
from jaeger_agent.ui.service import BusyError
from jaeger_agent.memory import memory
from jaeger_agent.core.scene import beats
from jaeger_agent.core.engine import GemmaMultimodal

operator = _operator  # Reuse the isolated runtime fixture.


def test_preferences_are_hot_scoped_validated_and_reject_stale_edits(operator):
    operator.start()
    wait_for(lambda: operator.status == "ready")
    runtime = operator.runtime
    prefs = preferences.patch(operator, {"changes": {"app": {"theme": "light"}}})
    assert prefs["settings"]["app"]["theme"] == "light" and not prefs["restarted"]
    assert operator.runtime is runtime
    with pytest.raises(BusyError, match="another window"):
        preferences.patch(
            operator,
            {"changes": {"app": {"theme": "dark"}}, "expected": {"app": {"theme": "dark"}}},
        )
    with pytest.raises(ValueError):
        preferences.patch(operator, {"changes": {"app": {"theme": "banana"}}})
    with pytest.raises(ValueError):
        preferences.patch(operator, {"changes": {"agent": {"missing": True}}})
    assert Settings.model_validate_json(operator.settings_path.read_text()).app.theme == "light"


def test_voice_advanced_and_all_model_options_round_trip(operator):
    data = operator.settings.model_dump()
    data["voice"].update(
        audio_mode="quasi",
        wake_required=True,
        barge_mode="continue",
        vision_enabled=True,
        output_mode="mirror",
    )
    data["agent"].update(
        temperature=0.3, gpu_layers=8, timeout_s=90, prune_stale_results=False, record_history=False
    )
    restored = Settings.model_validate(data)
    assert restored.voice.audio_mode == "quasi" and restored.agent.gpu_layers == 8
    assert Settings.model_validate({}).agent.provider == "llama_cpp"


def test_scheduler_defers_stopped_and_voice_then_dispatches_once(operator):
    future = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    row = schedules.save({"name": "planned", "prompt": "Test scheduled primary work", "at": future})
    assert row["cron"] == "@once"
    from jaeger_agent.memory import sqlite_store

    with sqlite_store.writer() as db:
        db.execute(
            "UPDATE schedules SET next_fire_at = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),),
        )
    operator.settings.automation.enabled = True
    schedules.tick(operator)
    assert schedules.listing()[0]["status"] == "active"
    operator.start()
    wait_for(lambda: operator.status == "ready")
    with operator.lock:
        operator.microphone = object()
        schedules.tick(operator)
        assert schedules.listing()[0]["status"] == "active"
        operator.microphone = None
        schedules.tick(operator)
    wait_for(lambda: not operator.requests)
    tasks = [t for t in operator.store.tasks() if t["kind"] == "scheduled"]
    assert len(tasks) == 1 and tasks[0]["status"] == "completed"
    assert schedules.listing()[0]["status"] == "done"
    schedules.tick(operator)
    assert len([t for t in operator.store.tasks() if t["kind"] == "scheduled"]) == 1


def test_schedule_pause_cancel_validation_and_claim_limit(operator):
    at = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    for name in ["first", "second"]:
        schedules.save({"name": name, "prompt": "Work", "at": at})
    schedules.change({"name": "first", "status": "paused"})
    assert (
        len(memory.claim_due_schedules(datetime.now(timezone.utc) + timedelta(minutes=2), limit=1))
        == 1
    )
    assert next(r for r in schedules.listing() if r["name"] == "first")["status"] == "paused"
    schedules.change({"name": "first", "status": "active"})
    schedules.change({"name": "first", "status": "cancelled"})
    with pytest.raises(ValueError):
        schedules.change({"name": "first", "status": "active"})
    with pytest.raises(ValueError):
        schedules.save({"prompt": "Work", "cron": "bad cron"})
    with pytest.raises(ValueError):
        schedules.save({"prompt": "Work", "at": "2020-01-01T00:00:00Z"})


def test_scene_syntax_and_manual_cue_never_call_model():
    expected = beats("emotion joy\nsay Hello, there\nlisten Your line\nwait 1")
    assert beats("emotion: joy\nsay: Hello, there\nlisten: Your line\nwait: 1") == expected
    engine = object.__new__(GemmaMultimodal)
    engine._scene = ["remaining"]
    engine._scene_expect = "expected"
    engine._turn = lambda: nullcontext()
    engine._respond_lock = threading.Lock()
    engine._force_listen_evt = threading.Event()
    engine._emit = lambda *args: None
    engine._scene_part = lambda lines: ""
    engine.continue_scene("human line")
    assert not engine.scene_status["waiting"]
    with pytest.raises(ValueError, match="no scene"):
        engine.continue_scene("late cue")


def test_export_omits_secret_values_and_credentials_can_be_removed(operator):
    operator.credential("TEST_API_KEY", "private-value")
    assert preferences.credentials(operator) == [{"name": "TEST_API_KEY", "configured": True}]
    assert "private-value" not in json.dumps(preferences.export_data(operator))
    preferences.delete_credential(operator, "TEST_API_KEY")
    assert preferences.credentials(operator) == []
    with pytest.raises(Exception):
        preferences.delete_credential(operator, "../../outside")


@pytest.mark.parametrize(
    "path",
    [
        "/api/integrations/save",
        "/api/integrations/test",
        "/api/permissions/answer",
        "/api/settings/patch",
        "/api/settings/credentials/delete",
        "/api/schedules/save",
        "/api/schedules/state",
        "/api/diagnostics",
        "/api/updates/check",
        "/api/scenes/check",
        "/api/scenes/cue",
    ],
)
def test_controls_reject_foreign_web_origins(operator, path):
    server = create_server(operator, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = Request(
            f"http://127.0.0.1:{server.server_port}" + path,
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "X-Jaeger-Request": "1",
                "Origin": "https://foreign.example",
            },
        )
        with pytest.raises(HTTPError) as error:
            urlopen(request)
        assert error.value.code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_stop_clears_waiting_script(operator):
    closed = []
    operator.engine = SimpleNamespace(
        force_listen=lambda: closed.append("stop"),
        end_scene=lambda: closed.append("scene"),
        close=lambda: None,
    )
    operator.stop()
    assert closed == ["stop", "scene"]
    operator.engine = None


def test_login_item_only_owns_its_plist(tmp_path, monkeypatch):
    from jaeger_agent.ui import login_item
    import plistlib

    monkeypatch.setattr(login_item.sys, "platform", "darwin")
    home = tmp_path
    (home / "Applications/Jaeger Agent.app").mkdir(parents=True)
    login_item.configure(True, home=home)
    path = home / "Library/LaunchAgents" / (login_item.LABEL + ".plist")
    value = plistlib.loads(path.read_bytes())
    assert value["ProgramArguments"] == [
        "/usr/bin/open",
        "-a",
        str(home / "Applications/Jaeger Agent.app"),
    ]
    unrelated = path.parent / "unrelated.plist"
    unrelated.write_text("keep")
    login_item.configure(False, home=home)
    assert not path.exists() and unrelated.read_text() == "keep"


def test_updates_are_read_only_and_do_not_assume_main(monkeypatch):
    from jaeger_agent.ui import updates

    calls = []

    def git(*args):
        calls.append(args)
        return {
            ("branch", "--show-current"): "dev",
            ("rev-parse", "HEAD"): "a" * 40,
            ("status", "--porcelain"): " M edit.py",
        }.get(args, "b" * 40 + " refs/heads/dev")

    monkeypatch.setattr(updates, "git", git)
    value = updates.info(check=True)
    assert value["branch"] == "dev" and value["dirty"] and value["differs"]
    assert calls[-1][-1] == "refs/heads/dev"
    assert all(c[0] not in {"pull", "reset", "checkout"} for c in calls)


def test_export_keeps_turns_beyond_the_ui_history_limit(operator):
    for number in range(510):
        operator.store.record(operator.session, str(number), "reply", "completed")
        operator.store.save_goal(str(number), f"Goal {number}", "", "planned")
    memory.remember("favorite_color", "blue", subject="Alice")
    exported = preferences.export_data(operator)
    assert len(exported["goals"]) == 510
    assert exported["facts"]["alice:favorite_color"] == "blue"
    turns = next(row["turns"] for row in exported["conversations"] if row["id"] == operator.session)
    assert len(turns) == 510 and turns[0]["user"] == "0"
