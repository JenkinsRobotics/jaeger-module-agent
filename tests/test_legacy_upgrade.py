"""Personal installs migrate by copy, with a usable UI and no source mutations."""
import hashlib
import json
import sqlite3

import pytest
import yaml

from jaeger_agent.ui import legacy_upgrade, settings
from jaeger_agent.ui.service import Operator


def digest(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def legacy(tmp_path):
    root = tmp_path / "Lilith" / ".jaeger_os" / "instances" / "default"
    (root / "memory").mkdir(parents=True)
    (root / "credentials").mkdir()
    (root / "identity.yaml").write_text(yaml.safe_dump({"name": "Lilith", "role": "Personal assistant", "personality": "Thoughtful", "voice_id": "af_bella"}))
    (root / "config.yaml").write_text(yaml.safe_dump({"model": {"backend": "llama_cpp", "model_path": "model.gguf", "ctx": 4096}, "display": {"show_tool_activity": True}, "plugins": {"autostart": ["telegram"]}}))
    (root / "active_character").write_text("hal_9000")
    (root / "credentials" / "TELEGRAM_BOT_TOKEN").write_text("fixture-only-token")
    (root / "credentials" / "TELEGRAM_ALLOWED_CHAT_IDS").write_text("123,-456")
    db = sqlite3.connect(root / "memory" / "sessions.db")
    db.executescript("CREATE TABLE sessions(id TEXT,title TEXT); CREATE TABLE messages(id INTEGER,session_id TEXT,role TEXT,text TEXT);")
    db.execute("INSERT INTO sessions VALUES ('chat','Saved conversation')")
    db.executemany("INSERT INTO messages VALUES (?,?,?,?)", [(1, "chat", "user", "Remember this"), (2, "chat", "assistant", "Remembered")])
    db.commit()
    db.close()
    return root


def test_migration_preserves_source_and_boots_new_operator(legacy, tmp_path, monkeypatch):
    before = digest(legacy)
    library = tmp_path / "avatars"
    (library / "hal_9000").mkdir(parents=True)
    (library / "hal_9000" / "avatar.yaml").write_text("default_representation: portrait")
    plan = legacy_upgrade.preview(str(legacy.parents[2]), library)
    assert plan["name"] == "Lilith" and plan["credential_count"] == 2
    assert "fixture-only-token" not in json.dumps(plan)
    destination = tmp_path / "upgraded"
    result = legacy_upgrade.prepare({**plan, "destination": str(destination), "credentials": True}, library)
    assert result["conversations"] == 1 and digest(legacy) == before
    config = settings.load(destination / "operator.json")
    assert config.robot_name == "Lilith" and config.voice.voice == "af_bella"
    assert config.agent.ctx == 4096 and config.app.show_chat_activity
    assert config.avatar.pack == "hal_9000" and not config.avatar.apply_persona
    assert not config.voice.enabled and not config.automation.enabled and not config.deepthink.enabled
    assert config.integrations[0].allowed_channels == ["123", "-456"]
    assert not config.integrations[0].enabled and not config.integrations[0].receive_messages
    assert (destination / "credentials" / "TELEGRAM_BOT_TOKEN").read_text() == "fixture-only-token"
    assert (destination / "credentials" / "TELEGRAM_BOT_TOKEN").stat().st_mode & 0o777 == 0o600
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    app = Operator(destination, background=False)
    try:
        assert app.snapshot()["robot_name"] == "Lilith"
        assert app.store.conversations()[0]["title"] == "Saved conversation"
        assert app.store.history("legacy-chat")[0]["answer"] == "Remembered"
    finally:
        app.close()
    assert digest(legacy) == before


def test_migration_without_credentials_does_not_copy_secrets(legacy, tmp_path):
    plan = legacy_upgrade.preview(str(legacy))
    target = tmp_path / "no-secrets"
    legacy_upgrade.prepare({**plan, "destination": str(target)})
    assert not (target / "credentials").exists()


def test_migration_rejects_stale_settings_and_existing_destination(legacy, tmp_path):
    plan = legacy_upgrade.preview(str(legacy))
    for target in (legacy, legacy / "child", tmp_path):
        with pytest.raises(ValueError, match="new folder"):
            legacy_upgrade.prepare({**plan, "destination": str(target)})
    (legacy / "identity.yaml").write_text("name: Changed")
    with pytest.raises(ValueError, match="changed"):
        legacy_upgrade.prepare({**plan, "destination": str(tmp_path / "new")})
    assert not (tmp_path / "new").exists()


def test_unsupported_history_fails_without_overwriting_anything(legacy, tmp_path):
    (legacy / "memory" / "sessions.db").write_bytes(b"not a database")
    before = digest(legacy)
    plan = legacy_upgrade.preview(str(legacy))
    with pytest.raises(ValueError, match="schema"):
        legacy_upgrade.prepare({**plan, "destination": str(tmp_path / "new")})
    assert not (tmp_path / "new").exists() and digest(legacy) == before


def test_home_assistant_legacy_token_reference_is_reused(legacy):
    (legacy / "credentials" / "HASS_TOKEN").write_text("old-ha-token")
    (legacy / "credentials" / "HASS_URL").write_text("http://house.local:8123")
    from jaeger_agent.ui.legacy_settings import settings_for
    config, _ = settings_for(legacy)
    home = next(c for c in config.integrations if c.transport == "homeassistant")
    assert home.token_env == "HASS_TOKEN" and home.url == "http://house.local:8123"
    assert not home.enabled and not home.allowed_services


def test_newer_memory_schema_is_rejected_before_publish(legacy, tmp_path):
    with sqlite3.connect(legacy / "memory" / "state.db") as db:
        db.executescript("CREATE TABLE schema_version(id INTEGER,version INTEGER); INSERT INTO schema_version VALUES(1,999);")
    before = digest(legacy)
    plan = legacy_upgrade.preview(str(legacy))
    with pytest.raises(ValueError, match="newer Agent"):
        legacy_upgrade.prepare({**plan, "destination": str(tmp_path / "new")})
    assert not (tmp_path / "new").exists() and digest(legacy) == before
