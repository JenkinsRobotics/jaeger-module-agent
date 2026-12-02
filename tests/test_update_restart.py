"""Restart activation, rollback, state isolation and preserved desktop launch identity."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from jaeger_agent.updates import restart, profile
from jaeger_agent.ui.update_lifecycle import server_command, desktop_command


def test_launch_commands_keep_state_port_title_and_models(tmp_path):
    args = SimpleNamespace(
        port=9876,
        runtime_python="/runtime/bin/python",
        rich_tui=True,
        title="Lilith",
        project=None,
        name="Test",
        model="model",
        hearing="tiny",
        no_open=True,
        start=True,
    )
    server = server_command(args, tmp_path)
    desktop = desktop_command(args, tmp_path, "Lilith")
    for command in [server, desktop]:
        assert command[command.index("--state-dir") + 1] == str(tmp_path)
        assert command[command.index("--port") + 1] == "9876"
    assert desktop[desktop.index("--title") + 1] == "Lilith" and "--rich-tui" in desktop
    assert desktop[desktop.index("--runtime-python") + 1] == "/runtime/bin/python"
    assert server[server.index("--model") + 1] == "model"


def plan(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    updates = state / ".updates"
    updates.mkdir()
    for name in ["operator.json", "memory.json", "chats.sqlite"]:
        (state / name).write_text("private-test-fixture")
    environment = tmp_path / "venv"
    environment.mkdir()
    (environment / "version").write_text("1.6.0")
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "version").write_text("1.6.1")
    profile.write(
        updates / "pending.json",
        dict(environment=str(environment), staged=str(staged), tag="v1.6.1"),
    )
    profile.write(updates / "status.json", dict(automatic=False, phase="ready"))
    profile.write(
        updates / "restart-plan.json",
        dict(
            command=["python", "-m", "app"],
            pids=[],
            cwd=str(tmp_path),
            health_url="http://127.0.0.1:9999/api/updates",
            state_dir=str(state),
        ),
    )
    return state, updates, environment


def test_restart_swaps_environment_and_keeps_private_state(tmp_path, monkeypatch):
    state, updates, environment = plan(tmp_path)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return json.dumps(dict(version="1.6.1", state_dir=str(state))).encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response())
    child = Mock(poll=lambda: None)
    spawn = Mock(return_value=child)
    monkeypatch.setattr(restart.subprocess, "Popen", spawn)
    restart.activate(updates / "restart-plan.json")
    assert (environment / "version").read_text() == "1.6.1"
    assert not (updates / "pending.json").exists()
    receipt = profile.read(updates / "status.json")
    assert receipt["phase"] == "complete" and receipt["automatic"] is False
    assert (Path(receipt["previous_environment"]) / "version").read_text() == "1.6.0"
    assert all(
        (state / name).read_text() == "private-test-fixture"
        for name in ["operator.json", "memory.json", "chats.sqlite"]
    )


def test_failed_new_start_restores_previous_environment(tmp_path, monkeypatch):
    state, updates, environment = plan(tmp_path)
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=OSError("offline")))
    spawn = Mock(return_value=Mock(poll=lambda: 1))
    monkeypatch.setattr(restart.subprocess, "Popen", spawn)
    restart.activate(updates / "restart-plan.json")
    assert (environment / "version").read_text() == "1.6.0"
    assert spawn.call_count == 2  # restarted the previous application
    receipt = profile.read(updates / "status.json")
    assert receipt["phase"] == "failed" and "exited" in receipt["error"]


def test_operator_route_restarts_process_not_only_inference(tmp_path, monkeypatch):
    import threading
    import queue
    from jaeger_agent.ui import updates
    from jaeger_agent.ui.routes import system
    from jaeger_agent.updates import catalog

    monkeypatch.setattr(catalog, "latest", lambda p: {})
    operator = SimpleNamespace(
        root=tmp_path,
        lock=threading.RLock(),
        _idle=lambda: None,
        jobs=queue.Queue(),
        microphone=None,
        project=None,
    )
    screen = SimpleNamespace(restart=None)
    args = SimpleNamespace(port=9876, no_open=True, start=False)
    monkeypatch.setenv("JAEGER_DESKTOP_PID", "123")
    monkeypatch.setenv("JAEGER_DESKTOP_RESTART_FILE", str(tmp_path / "request.json"))
    monkeypatch.setattr("os.kill", lambda *args: None)
    updates.configure_host(operator, screen, args, [])
    try:
        assert system.answer(screen, "POST", "/app/restart", {})[0] == 200
        assert profile.read(tmp_path / "request.json")["desktop_pid"] == 123
        assert operator.maintenance
    finally:
        operator.updates.preferences(False)
