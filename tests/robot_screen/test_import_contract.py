"""The import keeps project isolation, optional hardware and live updates."""

from types import SimpleNamespace
import pytest
from jaeger_agent.ui.robot.texts import Texts
from jaeger_agent.ui.robot.settings import SettingsStore
from jaeger_agent.ui.screen import Screen
from jaeger_agent.ui import hardware, guard
from .support import face


def test_editor_symlinks_cannot_escape_the_project(tmp_path):
    root = tmp_path / "robot"
    (root / "scenes").mkdir(parents=True)
    secret = tmp_path / "outside.scene"
    secret.write_text("outside")
    (root / "scenes/linked.scene").symlink_to(secret)
    texts = Texts(root)
    assert texts.editable() == []
    for action in (
        lambda: texts.read("scenes/linked.scene"),
        lambda: texts.write("scenes/linked.scene", "say Hello."),
    ):
        with pytest.raises(ValueError, match="inside"):
            action()
    assert secret.read_text() == "outside"


def test_hardware_missing_is_an_optional_route(monkeypatch):
    monkeypatch.setattr(hardware, "panel_stream", None)
    output = hardware.Hardware(lambda: object(), lambda: {})
    assert not output.available and list(output.read()) == []


def test_body_change_is_applied_and_saved_without_restart(project):
    body = face.open_pack_body("orbs", width=32, height=32)
    calls = []

    class Device:
        def __init__(self):
            self.body = body

        def swap_body(self, **kw):
            calls.append(kw)

    screen = Screen(SimpleNamespace(), root=project, face=face, device=Device())
    try:
        response = screen.apply_settings(
            {"player": {"avatar": "orbs/mochi"}, "stream": {"width": 64}}
        )
        assert calls[0]["representation"] == "mochi" and calls[0]["width"] == 64
        assert response["restart"] == [] and response["stage"] == body.viewer
        assert screen.settings_store.load()["player"]["avatar"] == "orbs/mochi"
        with pytest.raises(ValueError):
            screen.apply_settings({"player": {"avatar": "absent"}})
        assert screen.settings["player"]["avatar"] == "orbs/mochi"
    finally:
        screen.players.close_all()
        body.close()


def test_settings_of_two_projects_are_isolated(tmp_path):
    first = SettingsStore(None, tmp_path / "one/settings.json")
    second = SettingsStore(None, tmp_path / "two/settings.json")
    first.save({"panel": {"brightness": 0.2}})
    assert first.load()["panel"]["brightness"] == 0.2
    assert second.load()["panel"]["brightness"] == 1


def test_cross_site_fetch_metadata_is_refused_even_without_origin():
    assert guard.refused({"Host": "127.0.0.1:1234", "Sec-Fetch-Site": "cross-site"}, 1234)
