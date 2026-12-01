"""The hardware output as the app serves it: the settings that calibrate the panel, and the avatar's routes. The
conversion itself is jaeger-module-hardware's, and is tested there."""

import json
import struct
import urllib.error
import urllib.request

import pytest
from jaeger_agent.ui.robot import settings
from .support import Screen
from .support import face


def test_settings_lay_over_the_manifest_and_refuse_what_they_do_not_know(tmp_path):
    file = tmp_path / "settings.json"
    assert settings.load(manifest=None, file=file)["panel"]["width"] == 64
    settings.save({"panel": {"width": 32, "order": "GRB"}}, file=file)
    settings.save({"stream": {"fps": 15}}, file=file)
    loaded = settings.load(manifest=None, file=file)
    assert (
        loaded["panel"]["width"],
        loaded["panel"]["order"],
        loaded["panel"]["height"],
        loaded["stream"]["fps"],
    ) == (32, "GRB", 64, 15)
    settings.save({"panel": {"rotate": 90, "flip": True}}, file=file)
    for bad in (
        {"panel": {"width": 0}},
        {"panel": {"rotate": 45}},
        {"panel": {"flip": "yes"}},
        {"panel": {"colour": 1}},
        {"mind": {"tools": True}},
        {"panel": {"order": "XYZ"}},
        {"stream": {"fps": True}},
        [],
    ):
        with pytest.raises(ValueError):
            settings.save(bad, file=file)
    assert settings.load(manifest=None, file=file) == {
        **loaded,
        "panel": {**loaded["panel"], "rotate": 90, "flip": True},
    }
    file.write_text("not json")
    assert settings.load(manifest=None, file=file)["panel"]["width"] == 64


class Worker:
    ready, report, why = True, {}, ""

    def send(self, data):
        pass


def call(screen, path, body=None):
    request = urllib.request.Request(
        screen.url.rstrip("/") + path,
        data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "POST",
        headers={"Content-Type": "application/json", "X-Jaeger-Request": "1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.fixture
def app(tmp_path, monkeypatch):
    avatar = face.open_pack_body("orbs", width=32, height=32)
    screen = Screen(
        Worker(),
        {"name": "Orbs", "look": "orbs"},
        avatar=avatar,
        settings=settings.load(manifest=None, file=tmp_path / "settings.json"),
    ).start()
    yield screen, avatar
    screen.stop()
    avatar.close()


def test_the_avatar_route_says_who_is_on_stage_and_takes_commands(app):
    screen, avatar = app
    status, data = call(screen, "/avatar")
    assert status == 200 and (data["name"], data["look"], data["stream"]) == (
        "Orbs",
        "orbs",
        {"width": 32, "height": 32, "fps": 30},
    )
    assert "working" in data["offers"]["emotions"] and data["state"]["emotion"] == "neutral"
    assert call(screen, "/avatar/control", {"op": "emotion", "value": "working"}) == (
        200,
        {"ok": True},
    )
    assert call(screen, "/avatar")[1]["state"]["emotion"] == "working"
    assert call(screen, "/avatar/control", {"op": "emotion", "value": "nope"})[1]["ok"] is False


def test_the_hardware_stream_is_the_avatar_at_the_panels_size(app):
    screen, _avatar = app
    assert call(screen, "/settings", {"panel": {"width": 8, "height": 8, "order": "GRB"}})[0] == 200
    with urllib.request.urlopen(screen.url + "hardware/stream", timeout=10) as reader:
        for _ in range(60):
            w, h, _n = struct.unpack("<HHI", reader.read(8))
            pixels = reader.read(w * h * 3)
            if w and any(pixels):
                break
        else:
            pytest.fail("no picture on the hardware stream")
    assert (w, h, len(pixels)) == (8, 8, 192)


def test_settings_routes_refuse_what_they_do_not_know(app):
    screen, _ = app
    assert call(screen, "/settings")[1]["settings"]["panel"]["width"] == 64
    status, data = call(screen, "/settings", {"panel": {"brightness": 0.4}})
    assert (
        status == 200 and data["settings"]["panel"]["brightness"] == 0.4 and data["restart"] == []
    )
    assert call(screen, "/settings", {"panel": {"brightness": 9}})[0] == 400
    assert call(screen, "/settings", {"mind": {"tools": True}})[0] == 400


def test_a_bundle_avatar_has_no_hardware_stream_and_says_why():
    screen = Screen(Worker(), {"name": "Mochi"}).start()
    try:
        status, data = call(screen, "/hardware/stream")
        assert status == 404 and "pack avatar" in data["error"]
        assert call(screen, "/avatar")[1]["stream"] is None
    finally:
        screen.stop()
