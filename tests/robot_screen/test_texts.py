"""The editors' files and the routes around them: only these kinds, in these folders, and nothing unsound is saved."""

import json

import pytest

from .support import texts
from jaeger_agent.ui import routes


class App:
    restart = device = players = avatar = None
    config = {"look": "orbs"}
    texts = texts
    from .support import face

    class worker:
        ready, why, report = True, "", {"agent": {"model": "m", "tools": 107}, "ctx": 32768}


def get(route, **query):
    return routes.answer(App, "GET", route, {"?": query})


def post(path, body):
    return routes.answer(App, "POST", path, {**body, "?": {}})


def test_editable_lists_the_four_kinds():
    kinds = {row["kind"] for row in texts.editable()}
    assert kinds == {"mscript", "scene", "bitmap"}
    assert {"path": "assets/mscripts/demo_wink.mscript", "kind": "mscript"} in texts.editable()


@pytest.mark.parametrize(
    "path",
    [
        "../README.md",
        "/etc/passwd",
        "main.py",
        "assets/math/rainbow.py",
        "avatars/vita/avatar.yaml",
        "assets/mscripts/../../main.py",
        "",
        None,
        "assets/mscripts/deep/x.mscript",
    ],
)
def test_a_path_that_is_not_an_editors_file_is_refused(path):
    with pytest.raises(ValueError):
        texts.read(path)
    with pytest.raises(ValueError):
        texts.write(path, "x")


def test_every_shipped_editable_file_passes_its_own_check():
    wrong = {
        row["path"]: problem
        for row in texts.editable()
        if (problem := texts.check(row["path"], texts.read(row["path"])))
    }
    assert wrong == {}


def test_a_bitmap_is_checked_bit_for_bit():
    good = json.dumps({"type": "monochrome_packed", "width": 8, "height": 2, "data": [255, 0]})
    assert texts.check("assets/bitmaps/new.json", good) == ""
    assert "2 bytes" in texts.check(
        "assets/bitmaps/new.json",
        json.dumps({"type": "monochrome_packed", "width": 8, "height": 2, "data": [255]}),
    )
    assert texts.check("assets/bitmaps/new.json", "{not json")
    assert texts.check("assets/bitmaps/new.json", json.dumps({"type": "other"}))


def test_an_unsound_file_is_not_saved_and_a_sound_one_is(tmp_path, monkeypatch):
    for folder in ("assets/bitmaps", "assets/mscripts", ".mochi", "scenes"):
        (tmp_path / folder).mkdir(parents=True)
    monkeypatch.setattr(texts, "ROOT", tmp_path)
    with pytest.raises(ValueError):
        texts.write("assets/bitmaps/new.json", "{}")
    assert not (tmp_path / "assets/bitmaps/new.json").exists()
    good = json.dumps({"type": "monochrome_packed", "width": 4, "height": 1, "data": [240]})
    texts.write("assets/bitmaps/new.json", good)
    assert texts.read("assets/bitmaps/new.json") == good
    with pytest.raises(ValueError):
        texts.write("avatars/vita/avatar.yaml", "x: 1")


def test_the_routes():
    status, rows = get("/texts")
    assert status == 200 and len(rows) > 10
    status, data = get("/texts/file", path="assets/mscripts/demo_wink.mscript")
    assert status == 200 and data["kind"] == "mscript" and "[Main start]" in data["text"]
    assert post(
        "/texts/check", {"path": "assets/mscripts/demo_wink.mscript", "text": data["text"]}
    ) == (200, {"problem": ""})
    assert get("/texts/file", path="../main.py")[0] == 400
    assert post("/texts/file", {"path": "main.py", "text": "x"})[0] == 400
    assert get("/texts/nothing")[0] == 404


def test_assets_are_listed_by_kind_and_only_project_files_are_handed_out():
    status, rows = get("/assets")
    kinds = {row["kind"] for row in rows}
    assert (
        status == 200
        and {"math", "gif", "mscript", "bitmap", "picture"} <= kinds
        and "data" not in kinds
    )
    assert get("/assets/file", path=next(r["path"] for r in rows if r["kind"] == "gif"))[0] == 200
    for bad in ("../README.md", "main.py", "", "assets/nope.gif"):
        assert get("/assets/file", path=bad)[0] == 404


def test_system_reports_what_runs_and_perform_needs_an_agent():
    status, data = get("/system")
    assert status == 200 and (
        data["tools"],
        data["context"],
        data["avatar"],
        data["can_restart"],
    ) == (107, 32768, "orbs", False)
    assert post("/perform", {"script": "say: hi"})[0] == 503
    assert post("/perform", {"script": ""})[0] == 400
    assert post("/app/restart", {})[0] == 404
