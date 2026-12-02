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
    for path in ("/packs/../card", "/packs/nope/card", "/packs/ORBS/card", "/packs/orbs/other"):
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
