"""Connection transport, scoped settings and desktop approval boundaries."""

import json
import sys
import threading
import time
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import pytest
from jaeger_os.core.safety.permissions import (
    PermissionPolicy,
    PermissionRequest,
    PermissionTier,
    PolicyMode,
    PermissionDenied,
    use_policy,
)
from jaeger_agent.core.integrations import Integration, Integrations
from jaeger_agent.core import messaging_transport
from jaeger_agent.core.cancellation import turn_cancellation
from jaeger_agent.ui.service import Operator, BusyError
from jaeger_agent.ui.integration_settings import save, PRESETS
from jaeger_agent.ui.permissions import tool_policy
from jaeger_agent.ui.routes.connections import answer


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    app = Operator(tmp_path, background=False)
    yield app
    app.runtime = None
    app.close()


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert predicate()


def test_legacy_http_configuration_still_loads_and_presets_do_not_enable():
    c = Integration(name="old", url="http://localhost:8780/mcp")
    assert c.transport == "streamable_http" and not c.enabled and not c.allowed_tools
    assert {"aether", "discord", "slack", "rea", "minecraft"} <= {p["id"] for p in PRESETS}
    for patch in [
        dict(url="https://user:secret@example.com"),
        dict(transport="stdio"),
        dict(transport="discord"),
        dict(transport="slack", token_env="KEY", url="https://elsewhere.test"),
    ]:
        with pytest.raises(ValueError):
            Integration.model_validate({"name": "bad", **patch})


def test_hot_save_preserves_other_settings_runtime_and_rejects_stale(app):
    runtime = SimpleNamespace(_sessions={}, extra_tools=[], helpers=None)
    app.runtime = runtime
    c = Integration(
        name="studio", url="http://127.0.0.1:9/mcp", enabled=True, allowed_tools=["inspect"]
    )
    before = app.settings.model_dump()
    saved = save(app, {"connections": [c.model_dump()], "expected": []})
    assert app.runtime is runtime and len(runtime.extra_tools) == 3
    assert saved["settings"]["agent"] == before["agent"]
    assert saved["settings"]["avatar"] == before["avatar"]
    assert saved["settings"]["integrations"][0]["name"] == "studio"
    with pytest.raises(BusyError, match="another window"):
        save(app, {"connections": [], "expected": []})
    save(app, {"connections": [], "expected": [c.model_dump()]})
    assert runtime.extra_tools == []
    assert json.loads(app.settings_path.read_text())["integrations"] == []


def test_route_validation_and_host_query_metadata(app):
    screen = SimpleNamespace(operator=app)
    assert answer(screen, "GET", "/api/integrations/presets", {})[0] == 200
    assert (
        answer(
            screen, "POST", "/api/integrations/save", {"?": {}, "expected": [], "connections": []}
        )[0]
        == 200
    )
    c = Integration(name="a", url="http://localhost/mcp").model_dump()
    with pytest.raises(ValueError, match="unique"):
        save(app, {"connections": [c, c], "expected": []})


@pytest.mark.parametrize(
    "transport,identity",
    [("discord", {"id": "123", "username": "robot"}), ("slack", {"ok": True, "user": "U123"})],
)
def test_native_identity_checks_do_not_send_messages(monkeypatch, transport, identity):
    monkeypatch.setenv("CHAT_TEST_TOKEN", "private-token")
    calls = []

    def request(method, url, **kw):
        calls.append((method, url, kw))
        return SimpleNamespace(status_code=200, json=lambda: identity)

    monkeypatch.setattr(messaging_transport.requests, "request", request)
    cfg = Integration(name=transport, transport=transport, token_env="CHAT_TEST_TOKEN")
    result = Integrations([cfg]).request(transport)
    assert result["ok"] and result["tools"][0]["name"] == "send_message"
    assert len(calls) == 1 and calls[0][1].endswith(
        "/users/@me" if transport == "discord" else "/auth.test"
    )
    assert not calls[0][2]["allow_redirects"]
    assert "private-token" not in json.dumps(result)


@pytest.mark.parametrize(
    "transport,channel,response",
    [("discord", "123", {"id": "msg"}), ("slack", "C123", {"ok": True, "ts": "1.2"})],
)
def test_native_grants_and_message_payload(monkeypatch, transport, channel, response):
    monkeypatch.setenv("CHAT_TEST_TOKEN", "private-token")
    calls = []

    def request(method, url, **kw):
        calls.append(kw)
        return SimpleNamespace(status_code=200, json=lambda: response)

    monkeypatch.setattr(messaging_transport.requests, "request", request)
    cfg = Integration(
        name=transport,
        transport=transport,
        token_env="CHAT_TEST_TOKEN",
        enabled=True,
        allowed_tools=["send_message"],
        allowed_channels=[channel],
    )
    manager = Integrations([cfg])
    assert not manager.request(transport, "send_message", {"channel": "outside", "text": "hello"})[
        "ok"
    ]
    assert not calls
    assert manager.request(transport, "send_message", {"channel": channel, "text": "hello"})["ok"]
    if transport == "discord":
        assert calls[0]["json"]["allowed_mentions"] == {"parse": []}
    else:
        assert not calls[0]["json"]["unfurl_links"]


@pytest.mark.parametrize("response", [[], {}, {"ok": False, "error": "secret"}, {"ok": True}])
def test_slack_invalid_and_failed_responses_are_not_success(monkeypatch, response):
    monkeypatch.setenv("CHAT_TEST_TOKEN", "secret")
    monkeypatch.setattr(
        messaging_transport.requests,
        "request",
        lambda *a, **k: SimpleNamespace(status_code=200, json=lambda: response),
    )
    c = Integration(
        name="slack",
        transport="slack",
        token_env="CHAT_TEST_TOKEN",
        enabled=True,
        allowed_tools=["send_message"],
        allowed_channels=["C1"],
    )
    m = Integrations([c])
    result = m.request("slack", "send_message", {"channel": "C1", "text": "hello"})
    assert not result["ok"] and not m.health["slack"]["connected"]
    assert "secret" not in json.dumps(result)


def test_integration_tool_consults_host_policy_before_transport(monkeypatch):
    m = Integrations(
        [Integration(name="x", url="http://localhost/mcp", enabled=True, allowed_tools=["write"])]
    )
    calls = []
    monkeypatch.setattr(m, "request", lambda *a, **k: calls.append(a))
    tool = next(t for t in m.tools() if t.name == "integration_call")
    with use_policy(PermissionPolicy(mode=PolicyMode.READ_ONLY)), pytest.raises(PermissionDenied):
        tool.dispatch({"server": "x", "tool": "write", "arguments": {"text": "hello"}})
    assert not calls


@pytest.mark.parametrize("decision", [True, False])
def test_approval_single_use_and_cancel(app, decision):
    request = PermissionRequest(
        PermissionTier.EXTERNAL_EFFECT, "slack", "send_message", '{"channel":"C1","text":"Hello"}'
    )
    with ThreadPoolExecutor() as pool:
        future = pool.submit(app.approvals.confirm, request)
        wait_for(lambda: bool(app.approvals.listing()))
        row = app.approvals.listing()[0]
        assert "Hello" in row["summary"]
        app.approvals.decide(row["id"], decision)
        assert future.result(timeout=2) is decision
        with pytest.raises(ValueError):
            app.approvals.decide(row["id"], True)
    assert not app.approvals.listing()


def test_timeout_cancellation_and_host_modes(app):
    request = PermissionRequest(PermissionTier.EXTERNAL_EFFECT, "x", "write", "details")
    app.approvals.timeout = 0.02
    assert not app.approvals.confirm(request)
    app.approvals.timeout = 2
    cancel = threading.Event()

    def check():
        with turn_cancellation(cancel):
            return app.approvals.confirm(request)

    with ThreadPoolExecutor() as pool:
        future = pool.submit(check)
        wait_for(lambda: bool(app.approvals.listing()))
        cancel.set()
        assert not future.result(timeout=1)
    for mode in [PolicyMode.PAUSED, PolicyMode.READ_ONLY]:
        with use_policy(PermissionPolicy(mode=mode)):
            p = tool_policy(app.settings.agent, app.approvals)
            with pytest.raises(PermissionDenied):
                p.check(request)
    assert not app.approvals.listing()


def test_end_to_end_integration_dispatch_waits_for_operator(app, monkeypatch):
    cfg = Integration(name="x", url="http://localhost/mcp", enabled=True, allowed_tools=["write"])
    m = Integrations([cfg])
    called = []

    async def fake(*args):
        called.append(args)
        return {"ok": True, "output": "saved"}

    monkeypatch.setattr(m, "_request", fake)
    tool = next(t for t in m.tools() if t.name == "integration_call")

    def dispatch():
        with use_policy(tool_policy(app.settings.agent, app.approvals)):
            return tool.dispatch(
                {"server": "x", "tool": "write", "arguments": {"path": "output.md"}}
            )

    with ThreadPoolExecutor() as pool:
        future = pool.submit(dispatch)
        wait_for(lambda: bool(app.approvals.listing()))
        assert not called
        app.approvals.decide(app.approvals.listing()[0]["id"], True)
        assert future.result(timeout=2)["ok"]
    assert len(called) == 1


def test_real_stdio_mcp_lifecycle(tmp_path):
    pytest.importorskip("mcp")
    server = tmp_path / "mcp_server.py"
    server.write_text(
        'from mcp.server.fastmcp import FastMCP\nm=FastMCP("test")\n@m.tool()\ndef echo(text:str)->str:return text\nm.run(transport="stdio")\n'
    )
    c = Integration(
        name="local",
        transport="stdio",
        command=sys.executable,
        args=[str(server)],
        enabled=True,
        allowed_tools=["echo"],
    )
    m = Integrations([c])
    result = m.request("local")
    assert result["ok"], result
    assert result["tools"][0]["name"] == "echo"
    assert (
        m.request("local", "echo", {"text": "actual subprocess"})["output"] == "actual subprocess"
    )


def test_model_discovers_connections_without_secret_configuration(monkeypatch):
    monkeypatch.setenv("CHAT_TEST_TOKEN", "secret-value")
    cfg = Integration(
        name="slack",
        transport="slack",
        token_env="CHAT_TEST_TOKEN",
        enabled=True,
        allowed_tools=["send_message"],
    )
    manager = Integrations([cfg])
    tool = next(t for t in manager.tools() if t.name == "list_integrations")
    result = tool.dispatch({})
    assert result[0]["name"] == "slack"
    assert result[0]["allowed_tools"] == ["send_message"]
    assert "CHAT_TEST_TOKEN" not in json.dumps(result) and "secret-value" not in json.dumps(result)


def test_revoking_last_connection_removes_cached_dispatch(app):
    from test_robot_operator import Replay
    from jaeger_agent.core.runtime import DefaultAgentRuntime

    runtime = DefaultAgentRuntime(config={"helpers_enabled": False}, adapter=Replay())
    app.runtime = runtime
    try:
        cfg = Integration(name="x", url="http://localhost/mcp", enabled=True)
        save(app, {"connections": [cfg.model_dump()], "expected": []})
        agent = runtime.agent_for("robot")
        assert "integration_call" in agent._dispatch_by_name
        save(app, {"connections": [], "expected": [cfg.model_dump()]})
        assert "integration_call" not in agent._dispatch_by_name
        assert "list_integrations" not in agent._dispatch_by_name
    finally:
        runtime.close()
        app.runtime = None
