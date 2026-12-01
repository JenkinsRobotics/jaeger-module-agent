"""Virtual players: each a body of its own, beside the avatar and never touching it."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from jaeger_agent.ui.players import PlayerError
from .support import Players
from .support import Screen
from .support import face


class Worker:
    ready, report, why = True, {}, ""

    def listen(self):
        raise NotImplementedError

    def send(self, data):
        pass


@pytest.fixture
def players():
    made = Players(most=4)
    yield made
    made.close_all()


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


def test_open_list_and_close_a_player(players):
    row = players.open("orbs", size=64)
    assert (row["look"], row["size"], row["fps"], row["status"]) == ("orbs", 64, 30, "")
    assert "/view/index.html?token=" in row["viewer"] and "working" in row["offers"]["emotions"]
    assert [r["id"] for r in players.list()] == [row["id"]]
    players.close(row["id"])
    assert players.list() == []
    with pytest.raises(PlayerError) as gone:
        players.close(row["id"])
    assert gone.value.code == 404


def test_the_fifth_player_is_refused_and_the_four_remain(players):
    rows = [players.open("orbs", size=32) for _ in range(4)]
    with pytest.raises(PlayerError) as full:
        players.open("orbs", size=32)
    assert full.value.code == 409 and "Close one first" in str(full.value)
    assert [r["id"] for r in players.list()] == [r["id"] for r in rows]
    players.close(rows[0]["id"])
    assert players.open("orbs", size=32)["id"] not in {
        r["id"] for r in rows
    }  # the slot is free again, under a new name


@pytest.mark.parametrize(
    "look, size",
    [
        ("../mochi", 64),
        ("", 64),
        ("nope", 64),
        ("orbs/nope", 64),
        ("orbs", 8),
        ("orbs", 4096),
        ("orbs", "big"),
        (None, 64),
    ],
)
def test_a_request_that_cannot_be_met_says_why(players, look, size):
    with pytest.raises(PlayerError) as refused:
        players.open(look, size=size)
    assert refused.value.code == 400 and str(refused.value)
    assert players.list() == []


def test_driving_a_player_leaves_the_avatar_alone(players):
    avatar = face.open_pack_body(
        "orbs", width=32, height=32
    )  # stands for the body the agent and the hardware use
    try:
        before = {k: v for k, v in avatar.controller.snapshot().items() if k != "server_time_ms"}
        row = players.open("orbs", size=32)
        assert players.control(row["id"], "emotion", "working") == {"ok": True}
        assert players.control(row["id"], "emotion", "no-such-feeling")["ok"] is False
        players.close(row["id"])
        assert {
            k: v for k, v in avatar.controller.snapshot().items() if k != "server_time_ms"
        } == before
        assert avatar.channel is not None and avatar.status == ""
    finally:
        avatar.close()


def test_close_all_leaves_nothing_running(players):
    before = threading.active_count()
    for _ in range(3):
        players.open("orbs", size=32)
    assert threading.active_count() > before
    players.close_all()
    assert players.list() == [] and threading.active_count() <= before


def test_popout_uses_the_apps_window_when_it_has_one():
    opened = []
    players = Players(popout=lambda address, title: opened.append((address, title)))
    try:
        row = players.open("orbs", size=64)
        assert players.popout(row["id"]) is True and opened == [(row["viewer"], "orbs · 64 × 64")]
    finally:
        players.close_all()
    assert Players().popout is not None


def test_the_routes(players):
    screen = Screen(Worker(), {"name": "Mochi"}, players=players).start()
    try:
        status, looks = call(screen, "/looks")
        assert status == 200 and len(looks) == 2
        assert call(screen, "/players") == (200, [])
        status, row = call(screen, "/players", {"look": "orbs", "size": 64})
        assert status == 200 and row["look"] == "orbs"
        assert call(
            screen, f"/players/{row['id']}/control", {"op": "emotion", "value": "working"}
        ) == (200, {"ok": True})
        assert call(screen, f"/players/{row['id']}/popout", {}) == (200, {"native": False})
        assert call(screen, "/players", {"look": "../x"})[0] == 400
        assert call(screen, "/players/p999/close", {})[0] == 404
        assert call(screen, f"/players/{row['id']}/nothing", {})[0] == 404
        assert call(screen, f"/players/{row['id']}/close", {}) == (200, {})
        assert call(screen, "/players") == (200, [])
    finally:
        screen.http.shutdown()
        screen.http.server_close()


def test_an_app_without_players_says_so():
    screen = Screen(Worker(), {"name": "Mochi"}).start()
    try:
        assert call(screen, "/players") == (200, [])
        assert call(screen, "/looks")[0] == 200
    finally:
        screen.stop()


def test_an_asset_file_opens_as_a_player(players):
    row = players.open(
        "asset:assets/gifs/"
        + sorted(p.name for p in (face.project_root() / "assets/gifs").glob("*.gif"))[0],
        size=64,
    )
    assert (
        row["look"].startswith("asset:assets/gifs/")
        and row["status"] == ""
        and row["offers"]["emotions"] == []
    )
    assert players.control(row["id"], "emotion", "joy")["ok"] is False


@pytest.mark.parametrize(
    "name",
    [
        "asset:../README.md",
        "asset:/etc/passwd",
        "asset:README.md",
        "asset:assets/nope.gif",
        "asset:",
        "asset:venv/pyvenv.cfg",
    ],
)
def test_an_asset_outside_the_projects_asset_folders_is_refused(players, name):
    with pytest.raises(PlayerError) as refused:
        players.open(name, size=64)
    assert refused.value.code == 400 and players.list() == []


def test_close_all_also_closes_a_body_still_opening():
    from types import SimpleNamespace
    from jaeger_agent.ui.players import Players as SharedPlayers
    started, finish = threading.Event(), threading.Event()
    closed, failures = [], []
    def start():
        started.set()
        assert finish.wait(3)
    body = SimpleNamespace(start=start, close=lambda: closed.append(True))
    players = SharedPlayers(SimpleNamespace(open_pack_body=lambda *a, **kw: body))
    def open_player():
        try:
            players.open("orbs")
        except PlayerError as exc:
            failures.append(exc.code)
    opening = threading.Thread(target=open_player)
    opening.start()
    assert started.wait(3)
    players.close_all()
    finish.set()
    opening.join(3)
    assert not opening.is_alive()
    assert closed == [True] and failures == [409]
    assert players.list() == []
