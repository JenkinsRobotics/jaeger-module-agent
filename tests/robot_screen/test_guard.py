"""Only this app's own page may talk to its server; a script cannot be made to run code from outside the project."""

import json
import urllib.error
import urllib.request

import pytest

from jaeger_agent.ui import guard
from jaeger_agent.ui.players import PlayerError
from .support import Players
from .support import Screen
from .support import face


class Worker:
    ready, report, why = True, {}, ""
    sent = []

    def send(self, data):
        self.sent.append(data)


@pytest.fixture
def screen():
    made = Screen(Worker(), {"name": "Mochi"}).start()
    yield made
    made.stop()


def post(screen, path, body, **headers):
    request = urllib.request.Request(
        screen.url.rstrip("/") + path,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-Jaeger-Request": "1", **headers},
    )
    try:
        return urllib.request.urlopen(request, timeout=5).status
    except urllib.error.HTTPError as error:
        return error.code


def test_the_apps_own_page_is_let_through(screen):
    own = screen.url.rstrip("/")
    assert post(screen, "/agent/text", {"text": "hi"}, Origin=own) == 200
    assert (
        post(screen, "/agent/text", {"text": "hi"}) == 200
    )  # a program on this machine: no Origin


def test_a_page_elsewhere_cannot_type_to_the_agent_or_change_anything(screen):
    Worker.sent.clear()
    for path, body in (
        ("/agent/text", {"text": "run a command"}),
        ("/settings", {"panel": {"width": 8}}),
        ("/perform", {"script": "say: hi"}),
        ("/app/restart", {}),
        ("/players", {"look": "orbs"}),
        ("/texts/file", {"path": "scenes/x.scene", "text": "say: hi"}),
    ):
        assert post(screen, path, body, Origin="https://evil.example") == 403, path
    assert Worker.sent == [] and screen.settings["panel"]["width"] == 64


def test_a_name_pointed_at_this_machine_is_refused(screen):
    assert post(screen, "/agent/text", {"text": "hi"}, Host="evil.example") == 403
    request = urllib.request.Request(screen.url + "texts", headers={"Host": "evil.example:80"})
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)
    assert refused.value.code == 403


def test_what_is_refused_and_what_is_not():
    assert guard.refused({"Host": "127.0.0.1:5000"}, 5000) == ""
    assert guard.refused({"Host": "localhost:5000", "Origin": "http://localhost:5000"}, 5000) == ""
    assert guard.refused({"Host": "127.0.0.1:5001"}, 5000)
    assert guard.refused({"Host": "127.0.0.1:5000", "Origin": "null"}, 5000)
    assert guard.refused({}, 5000)


def test_a_request_too_large_is_refused(screen):
    request = urllib.request.Request(
        screen.url + "agent/text",
        data=b"x",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Jaeger-Request": "1",
            "Content-Length": str(guard.LARGEST_POST + 1),
        },
    )
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)
    assert refused.value.code == 413


def test_a_page_cannot_say_where_a_scripts_code_comes_from():
    players = Players()
    try:
        for bad in (
            {"params": {"asset_root": "/"}},
            {"params": {"code_roots": ["/"]}},
            {"adapter": "nonsense"},
            {"params": "x"},
        ):
            with pytest.raises(PlayerError):
                players.open("asset:assets/mscripts/demo_wink.mscript", size=64, **bad)
        assert players.list() == []
        with pytest.raises(PlayerError):
            players.open(
                "asset:assets/../dev/tools/sync_avatars.py", size=64
            )  # outside the asset folders
        stray = face.project_root() / "scenes/zz_stray.py"
        stray.write_text("raise SystemExit('this file was run')\n")
        try:
            with pytest.raises(PlayerError, match="assets/math"):
                players.open(
                    "asset:scenes/zz_stray.py", size=64
                )  # inside them, but not where code is played from
        finally:
            stray.unlink()
    finally:
        players.close_all()


def test_a_script_naming_code_outside_the_allowed_folders_does_not_run_it(tmp_path, monkeypatch):
    marker = tmp_path / "ran.txt"
    script = face.project_root() / "scenes/zz_guard_check.mscript"
    tool = face.project_root() / "dev/tools/zz_guard_check.py"
    tool.write_text(f"open({str(marker)!r}, 'w').write('ran')\n")
    script.write_text(
        "[Resources start]\nK[1]: 'dev/tools/zz_guard_check.py'\n[Resources end]\n\n[Main start]\nMATH K[1] D[1.0]\n[Main end]\n"
    )
    body = face.open_asset_body("scenes/zz_guard_check.mscript", width=8, height=8)
    try:
        reader = body.frames()
        for _ in range(30):
            next(reader)
            if body.status:
                break
        reader.close()
        assert "outside" in body.status and not marker.exists()
    finally:
        body.close()
        script.unlink()
        tool.unlink()


def test_restarting_from_the_app_wears_the_avatar_chosen_in_the_app():
    from jaeger_agent.body import arguments

    assert arguments.restart_arguments(
        [
            "mochi_live.py",
            "--avatar",
            "vita",
            "--mute",
            "--bundle",
            "--avatar=jp01",
            "--tools",
            "short",
        ]
    ) == ["mochi_live.py", "--mute", "--tools", "short"]


def test_an_avatar_that_does_not_exist_is_refused_when_it_is_saved(screen, tmp_path, monkeypatch):
    own = screen.url.rstrip("/")
    assert post(screen, "/settings", {"player": {"avatar": "nobody"}}, Origin=own) == 400
    assert post(screen, "/settings", {"player": {"avatar": "orbs/mochi"}}, Origin=own) == 400
    assert post(screen, "/settings", {"player": {"avatar": ""}}, Origin=own) == 200
