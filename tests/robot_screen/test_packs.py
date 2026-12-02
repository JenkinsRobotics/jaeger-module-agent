"""The library's pack rows and card pictures."""

from types import SimpleNamespace

from jaeger_agent.ui.replies import File
from jaeger_agent.ui.routes import packs

from .support import face


def app():
    return SimpleNamespace(face=face)


def test_a_pack_row_says_its_name_and_version():
    status, rows = packs.answer(app(), "GET", "/packs", {})
    assert status == 200 and [r["pack"] for r in rows] == ["orbs"]
    assert rows[0]["name"] and rows[0]["version"]


def test_a_card_is_served_only_from_inside_its_pack(project):
    folder = project / "avatars/orbs"
    (folder / "card.png").write_bytes(b"\x89PNG")
    (project / "secret.png").write_bytes(b"\x89PNG")
    assert packs.card(folder, {"card": "card.png"}) == (folder / "card.png").resolve()
    for named in ("../../secret.png", str(project / "secret.png"), "avatar.yaml", "", None):
        assert packs.card(folder, {"card": named}) is None


def test_card_route_refuses_names_that_are_not_packs():
    for path in ("/packs/../card", "/packs/nope/card", "/packs/ORBS/card", "/packs/orbs/other", "/packs/../files"):
        assert packs.answer(app(), "GET", path, {})[0] == 404
    reply = packs.answer(app(), "GET", "/packs/orbs/card", {})
    assert reply[0] == 404 or isinstance(reply[1], File)


def test_pack_metadata_uses_the_library_folder_for_card_routes(project, monkeypatch):
    original = packs.describe
    def aliased(folder):
        data, profile = original(folder)
        return {**data, "avatar": "canonical-orbs"}, profile
    monkeypatch.setattr(packs, "describe", aliased)
    assert packs.listing(project / "avatars")[0]["pack"] == "orbs"


def test_pack_files_are_listed_and_only_media_inside_the_pack_is_served(project):
    folder = project / "avatars/orbs"
    (folder / "tool.py").write_text("print(1)")
    (project / "secret.png").write_bytes(b"\x89PNG")
    status, rows = packs.answer(app(), "GET", "/packs/orbs/files", {})
    kinds = {r["path"]: r["kind"] for r in rows}
    assert status == 200 and kinds["avatar.yaml"] == "text" and kinds["tool.py"] == ""
    assert isinstance(packs.answer(app(), "GET", "/packs/orbs/file", {"?": {"path": "avatar.yaml"}})[1], File)
    for named in ("tool.py", "../../secret.png", str(project / "secret.png"), "nope.png", "", None):
        assert packs.answer(app(), "GET", "/packs/orbs/file", {"?": {"path": named}})[0] == 404


def test_pack_file_preview_refuses_hidden_paths_and_symlinks(project):
    folder=project / "avatars/orbs"
    (folder / ".private.json").write_text('{"secret": "not-an-asset"}')
    (folder / "alias.json").symlink_to(folder / ".private.json")
    for name in (".private.json", "alias.json"):
        assert packs.answer(app(), "GET", "/packs/orbs/file", {"?":{"path":name}})[0]==404


def test_card_summary_uses_authored_traits_and_default_appearance(project, monkeypatch):
    original = packs.describe
    def authored(folder):
        data, profile = original(folder)
        return {**data, "default_representation": "face"}, {**profile, "character": {
            "identity": {"role": "A precise companion"},
            "traits": {"expression": {"warmth": .55, "formality": .9, "humor": .8},
                       "special": {"perception": .95, "invalid": float("nan"), "flag": True,
                                   "overflow": 2, "string": "high"}}}}
    monkeypatch.setattr(packs, "describe", authored)
    row = packs.listing(project / "avatars")[0]
    assert row["role"] == "A precise companion"
    assert row["default_representation"] == "face"
    assert row["traits"] == [{"name": "perception", "value": 95},
                             {"name": "formality", "value": 90}, {"name": "humor", "value": 80}]
    assert packs.trait_summary({}) == []
