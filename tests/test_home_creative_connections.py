"""Native integration scopes and routes; no real devices or paid generation."""

import pytest
from jaeger_agent.core.integrations import Integration, Integrations
from jaeger_agent.core import creative_home_transport as native


def test_home_service_targets_cannot_escape_grants(monkeypatch):
    calls = []
    monkeypatch.setattr(native, "_http", lambda *a, **kw: calls.append((a, kw)) or [])
    cfg = Integration(
        name="home",
        transport="homeassistant",
        url="http://home.local:8123",
        token_env="HA",
        allowed_targets=["light.desk"],
        allowed_services=["light.turn_on"],
    )
    native.request(
        cfg,
        "call_service",
        {"entity": "light.desk", "service": "light.turn_on", "data": {"brightness": 80}},
    )
    assert calls[0][0][2] == "http://home.local:8123/api/services/light/turn_on"
    assert calls[0][0][3] == {"brightness": 80, "entity_id": "light.desk"}
    for args in (
        {"entity": "light.other", "service": "light.turn_on"},
        {"entity": "light.desk", "service": "lock.unlock"},
        {"entity": "light.desk", "service": "light.turn_on", "data": {"entity_id": "all"}},
    ):
        with pytest.raises(ValueError):
            native.request(cfg, "call_service", args)
    assert len(calls) == 1


def test_fal_discovery_is_read_only_and_tracking_uses_owner_app(monkeypatch):
    calls = []
    monkeypatch.setattr(
        native, "_http", lambda *a, **kw: calls.append((a, kw)) or {"request_id": "abc"}
    )
    cfg = Integration(
        name="art", transport="fal", token_env="FAL_KEY", allowed_targets=["fal-ai/flux/schnell"]
    )
    assert native.request(cfg)["ok"]
    assert calls[-1][0][1] == "GET" and "/pricing" in calls[-1][0][2]
    native.request(cfg, "submit", {"model": "fal-ai/flux/schnell", "input": {"prompt": "test"}})
    assert calls[-1][0][1:3] == ("POST", "https://queue.fal.run/fal-ai/flux/schnell")
    native.request(cfg, "status", {"model": "fal-ai/flux/schnell", "request_id": "abc"})
    assert calls[-1][0][2] == "https://queue.fal.run/fal-ai/flux/requests/abc/status"
    native.request(cfg, "cancel", {"model": "fal-ai/flux/schnell", "request_id": "abc"})
    assert calls[-1][0][1] == "PUT"
    with pytest.raises(ValueError):
        native.request(cfg, "submit", {"model": "evil/other", "input": {}})
    with pytest.raises(ValueError):
        native.request(cfg, "result", {"model": "fal-ai/flux/schnell", "request_id": "../escape"})
    with pytest.raises(ValueError):
        Integration(name="art", transport="fal", token_env="FAL_KEY", url="https://evil.example")


def test_disabled_services_do_not_gain_tool_access(monkeypatch):
    cfg = Integration(
        name="home", transport="homeassistant", url="http://home.local:8123", token_env="HA"
    )
    manager = Integrations([cfg])
    assert not manager.request("home", "call_service", {})["ok"]
    assert not manager.tools()
