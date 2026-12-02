"""Standalone host contracts and fresh body sessions retain the primary worker."""
from types import SimpleNamespace
import json
import threading
import pytest
from jaeger_os.core.safety.permissions import PermissionPolicy, PolicyMode, PermissionDenied, use_policy
from jaeger_agent.core.host_services import use_services
from jaeger_agent.core.integrations import Integration, Integrations
from jaeger_agent.core import workspace
from jaeger_agent.tools.plugins import list_plugins, setup_plugin
from jaeger_agent.tools.identity_tools import set_name
from jaeger_agent.body.device import Device
from jaeger_agent.ui.service import Operator
from jaeger_agent.ui.permissions import tool_policy
from jaeger_agent.ui.agent_identity import set_name as operator_name


def test_plugin_catalog_uses_host_manager_and_presets(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "_layout", workspace.DefaultWorkspace(tmp_path))
    manager = Integrations([Integration(name="studio", url="http://localhost:9", enabled=True, allowed_tools=["inspect"])])
    manager.health["studio"] = {"connected": True}
    with use_services({"integrations": lambda: manager}):
        rows = list_plugins()["plugins"]
        assert rows[0]["name"] == "studio" and rows[0]["status"] == "connected"
        assert {"discord", "slack", "aether"} <= {r["name"] for r in rows}
        assert setup_plugin("slack")["steps"]
    assert not any(row["name"] == "studio" for row in list_plugins()["plugins"])


def test_plugin_inventory_retains_module_and_manifest_requirements(tmp_path, monkeypatch):
    from jaeger_os.core import modules
    from jaeger_agent.core.plugin_inventory import requirements
    monkeypatch.setattr(workspace, "_layout", workspace.DefaultWorkspace(tmp_path))
    spec = SimpleNamespace(module="telegram", name="Telegram", version="1", requires_libraries=[], requires_platform=[])
    monkeypatch.setattr(modules, "discover_modules", lambda: {"messaging": [spec]})
    plugin = tmp_path / "plugins" / "custom_manifest"
    plugin.mkdir(parents=True)
    (plugin / "plugin.yaml").write_text("name: custom_manifest\nrequires:\n  platform: [unsupported-test-os]\n  env: [JAEGER_TEST_MISSING_TOKEN]\n")
    rows = list_plugins()["plugins"]
    module = next(row for row in rows if row["name"] == "telegram" and row["status"] == "installed_not_connected")
    assert module["status"] == "installed_not_connected" and not module["enabled"]
    assert setup_plugin("telegram")["steps"]
    custom = next(row for row in rows if row["name"] == "custom_manifest")
    assert custom["status"] == "unsupported_on_this_platform"
    assert custom["env_required"] == {"JAEGER_TEST_MISSING_TOKEN": False}
    assert setup_plugin("custom_manifest")["blocked"]
    assert requirements({"requires": "bad data"})["platform_ok"]


def test_model_manager_cancel_and_shutdown(tmp_path, monkeypatch):
    from jaeger_agent.ui.model_manager import ModelManager
    from jaeger_agent.core import model_download
    entered = threading.Event()
    def blocked(name, *, cancel, progress):
        entered.set()
        assert cancel.wait(2)
        raise InterruptedError()
    monkeypatch.setattr(model_download, "download", blocked)
    manager = ModelManager(tmp_path)
    manager.start("e4b")
    assert entered.wait(2)
    with pytest.raises(ValueError, match="already running"):
        manager.start("e4b")
    manager.close()
    assert manager.job["status"] == "cancelled"
    with pytest.raises(ValueError, match="closed"):
        manager.start("e4b")


def test_name_tool_uses_live_operator_and_respects_readonly(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    app = Operator(tmp_path, background=False)
    try:
        with use_policy(PermissionPolicy()):
            policy = tool_policy(app.settings.agent)
        with use_policy(policy), use_services({"set_name": lambda name: operator_name(app, name)}):
            assert set_name("Test robot")["ok"]
        assert app.settings.robot_name == "Test robot"
        assert json.loads(app.settings_path.read_text())["robot_name"] == "Test robot"
        with use_policy(PermissionPolicy(mode=PolicyMode.READ_ONLY)), pytest.raises(PermissionDenied):
            set_name("No")
        assert app.settings.robot_name == "Test robot"
    finally:
        app.close()


def test_body_new_chat_changes_session_on_existing_worker():
    calls = []
    device = object.__new__(Device)
    device.lock = threading.RLock()
    device.swapping = threading.Event()
    device.first = {"session": "original", "persona": "You are Jaeger", "voice": "voice-a"}
    device.stop = lambda: calls.append("stop")
    device.host = SimpleNamespace(ask=lambda data, **kw: calls.append(data))
    device.new_conversation()
    assert calls[0] == "stop"
    assert calls[1]["op"] == "persona" and not calls[1]["preserve_history"]
    assert calls[1]["session"] != "original" and calls[1]["voice"] == "voice-a"
    assert device.first["session"] == calls[1]["session"]
    assert not device.swapping.is_set()


def test_body_failed_new_chat_preserves_previous_session():
    device = object.__new__(Device)
    device.lock = threading.RLock()
    device.swapping = threading.Event()
    device.first = {"session": "original"}
    device.stop = lambda: None
    def fail(*a, **k): raise RuntimeError("not ready")
    device.host = SimpleNamespace(ask=fail)
    with pytest.raises(RuntimeError):
        device.new_conversation()
    assert device.first["session"] == "original" and not device.swapping.is_set()


def test_body_new_chat_preserves_another_switch_reservation():
    device = object.__new__(Device)
    device.lock = threading.RLock()
    device.swapping = threading.Event()
    device.swapping.set()
    with pytest.raises(RuntimeError, match="changing"):
        device.new_conversation()
    assert device.swapping.is_set()


def test_host_name_refresh_keeps_session_history(tmp_path, monkeypatch):
    from jaeger_agent import Message
    from jaeger_agent.core.runtime import DefaultAgentRuntime
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    monkeypatch.setattr(workspace, "_layout", workspace.DefaultWorkspace(tmp_path).create())
    adapter = SimpleNamespace(close=lambda: None)
    runtime = DefaultAgentRuntime(adapter=adapter, config={"tools_enabled": False, "persist_sessions": False})
    name = ["Jaeger"]
    runtime.host_services = {"identity_name": lambda: name[0]}
    try:
        agent = runtime.agent_for("test", system_prompt="Be helpful")
        agent.messages.append(Message(role="user", content="Keep this"))
        name[0] = "New name"
        assert runtime.agent_for("test") is agent
        assert agent.system_prompt == 'Your name is "New name".\nBe helpful'
        assert agent.messages[-1]["content"] == "Keep this"
        assert runtime.agent_for("test").system_prompt.count("Your name is") == 1
    finally:
        runtime.close()
