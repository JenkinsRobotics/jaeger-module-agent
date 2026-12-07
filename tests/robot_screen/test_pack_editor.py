"""Pack authoring preserves assets and policy, and never publishes an invalid draft."""

from copy import deepcopy
from types import SimpleNamespace
import hashlib

import pytest

from jaeger_agent.ui.routes import pack_editor
from jaeger_agent.ui.robot import pack_document
from .support import face


def app(project, operator=None):
    return SimpleNamespace(face=face, root=project, operator=operator)


def document(project):
    return pack_editor.answer(app(project), "GET", "/packs/orbs/document", {})[1]


def update(project, reply, **patch):
    data = deepcopy(reply["document"])
    data.update(patch)
    return pack_editor.answer(
        app(project),
        "POST",
        "/packs/orbs/document",
        {"document": data, "revision": reply["revision"]},
    )


def test_edit_roundtrip_and_backup_leave_source_assets_unchanged(project):
    folder = project / "avatars/orbs"
    paths = [p for p in folder.rglob("*") if p.is_file() and p.name != "avatar.yaml"]
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    reply = document(project)
    raw = (folder / "avatar.yaml").read_bytes()
    data = deepcopy(reply["document"])
    key = data["default_profile"]
    data["profiles"][key]["character"].update(
        identity={"role": "A test character", "voice_id": "am_michael"},
        traits={"expression": {"warmth": 0.72}},
        prompt={"soul": "Test narrative"},
    )
    status, saved = update(project, reply, profiles=data["profiles"])
    assert status == 200 and saved["revision"] != reply["revision"]
    assert (
        document(project)["document"]["profiles"][key]["character"]["traits"]["expression"][
            "warmth"
        ]
        == 0.72
    )
    assert (project / ".jaeger/pack-backups/orbs" / f"{reply['revision']}.yaml").read_bytes() == raw
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths} == before


def test_stale_editor_cannot_overwrite_newer_pack(project):
    reply = document(project)
    assert update(project, reply, name="New name")[0] == 200
    assert update(project, reply, name="Stale name")[0] == 409
    assert document(project)["document"]["name"] == "New name"


@pytest.mark.parametrize("change", ["asset", "default", "source", "permissions", "trait", "shape"])
def test_invalid_edits_leave_manifest_identical(project, change):
    reply = document(project)
    data = deepcopy(reply["document"])
    profile = data["profiles"][data["default_profile"]]["character"]
    if change == "asset":
        data["profiles"][data["default_profile"]]["card"] = "../outside.png"
    elif change == "default":
        data["default_representation"] = "missing"
    elif change == "source":
        data["sources"] = {}
    elif change == "permissions":
        profile["permissions"] = {"shell": True}
    elif change == "trait":
        profile["traits"] = {"expression": {"warmth": 200}}
    else:
        profile["prompt"] = {"speech_patterns": "not a list"}
    before = (project / "avatars/orbs/avatar.yaml").read_bytes()
    status, _ = update(project, reply, **data)
    assert status == 400
    assert (project / "avatars/orbs/avatar.yaml").read_bytes() == before


def test_check_does_not_write_and_rejects_escaping_library(project):
    reply = document(project)
    reply["document"]["name"] = "Draft"
    status, checked = pack_editor.answer(app(project), "POST", "/packs/orbs/check", reply)
    assert status == 200 and checked["document"]["name"] == "Draft"
    assert document(project)["document"]["name"] != "Draft"
    outside = project / "external"
    outside.mkdir()
    (outside / "avatar.yaml").write_text("schema: avatar/v1")
    (project / "avatars/escape").symlink_to(outside)
    assert pack_editor.answer(app(project), "GET", "/packs/escape/document", {})[0] == 400


def test_persona_is_explicit_and_updates_only_instructions_and_optional_voice(project):
    calls = []
    operator = SimpleNamespace(configure_chat=calls.append)
    reply = document(project)
    profile = reply["document"]["default_profile"]
    patch = {"profile": profile, "revision": reply["revision"], "voice": False}
    assert not calls
    status, _ = pack_editor.answer(app(project, operator), "POST", "/packs/orbs/persona", patch)
    assert status == 200
    assert set(calls[0]) == {"agent"} and set(calls[0]["agent"]) == {"system_prompt"}
    assert (
        pack_editor.answer(
            app(project, operator), "POST", "/packs/orbs/persona", {**patch, "revision": "stale"}
        )[0]
        == 409
    )
    assert len(calls) == 1


def test_activation_uses_existing_body_switch_and_forces_reload(project):
    calls = []
    host = app(project)
    host.apply_settings = lambda settings, **options: (
        calls.append((settings, options)) or {"ok": True}
    )
    reply = document(project)
    look = reply["document"]["default_representation"]
    assert pack_editor.answer(host, "POST", "/packs/orbs/activate", {"look": look})[0] == 200
    assert calls == [({"player": {"avatar": f"orbs/{look}"}}, {"force_avatar": True})]
    assert pack_editor.answer(host, "POST", "/packs/orbs/activate", {"look": "missing"})[0] == 400
    assert len(calls) == 1


def test_disabled_avatar_is_not_reported_as_active(project):
    from jaeger_agent.ui.routes import settings

    host = app(
        project, SimpleNamespace(settings=SimpleNamespace(avatar=SimpleNamespace(enabled=False)))
    )
    host.settings = {"player": {"avatar": "orbs/mochi"}}
    assert settings.answer(host, "GET", "/settings", {})[1]["active_avatar"] == ""
    host.operator.settings.avatar.enabled = True
    assert settings.answer(host, "GET", "/settings", {})[1]["active_avatar"] == "orbs/mochi"


def test_whole_avatar_selection_composes_persona_voice_and_keeps_instance_state(project):
    import threading
    from jaeger_agent.ui.service import Operator
    from jaeger_agent.ui.avatar_selection import select, runtime_settings
    from jaeger_agent.ui import settings

    reply = document(project)
    profile = reply["document"]["default_profile"]
    reply["document"]["profiles"][profile]["character"].update(
        name="Character One",
        identity={"role": "A complete character", "voice_id": "am_michael"},
        traits={"expression": {"warmth": 0.95}},
    )
    assert update(project, reply, profiles=reply["document"]["profiles"])[0] == 200
    op = Operator(project / "instance", background=False)
    op.settings.avatar.library_dir = str(project / "avatars")
    op.settings.agent.system_prompt = "Standing operator instructions"
    op.settings.voice.voice = "af_heart"
    op.store.save("kept-chat", [{"role": "user", "content": "Keep my conversation"}])
    baseline = op.settings.agent.model_dump()
    host = app(project, op)
    host.lock = threading.RLock()
    host.settings = {"stream": {}}
    host.choice = SimpleNamespace(body_request=lambda *_: None)
    host.sync_avatar = lambda *_: None
    try:
        op.settings.app.remember_avatar = False  # session-only activation
        select(host, "orbs", {"profile": profile})
        agent, voice = runtime_settings(op.settings)
        assert (
            "Standing operator instructions" in agent.system_prompt
            and "Character One" in agent.system_prompt
        )
        assert voice.voice == "am_michael"
        assert op.settings.agent.model_dump() == baseline
        assert op.settings.voice.voice == "af_heart"
        assert op.store.load("kept-chat")[0]["content"] == "Keep my conversation"
        assert op.status == "stopped" and op.runtime is None
        assert op.settings.avatar_default.pack == "jaeger"
        select(host, "orbs", {"profile": profile, "make_default": True})
        saved = settings.load(op.settings_path)
        assert saved.avatar_default.pack == "orbs" and saved.avatar_default.apply_persona
        op.settings.app.remember_avatar = True  # the default: Activate alone is remembered
        op.settings.avatar_default.pack = "jaeger"
        assert select(host, "orbs", {"profile": profile})["remembered"]
        assert settings.load(op.settings_path).avatar_default.pack == "orbs"
        with pytest.raises(pack_document.Conflict):
            select(host, "orbs", {"revision": "stale"})
    finally:
        op.close()
    other = Operator(project / "instance", background=False)
    try:
        assert other.settings.avatar.pack == "orbs"
        assert runtime_settings(other.settings)[1].voice == "am_michael"
    finally:
        other.close()
