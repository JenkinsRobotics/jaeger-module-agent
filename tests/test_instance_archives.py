"""Instance archives restore complete persisted state without overwriting a live root."""

import base64
import json
import sqlite3
import zipfile
from types import SimpleNamespace
import pytest

from jaeger_agent.core import instance_archive as archive
from jaeger_agent.ui import instance_backups as backups, settings
from jaeger_agent.ui.service import Operator
from jaeger_agent.ui.routes.backups import answer


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "instance"
    root.mkdir()
    settings.save(root / "operator.json", settings.Settings())
    (root / "memory").mkdir()
    db = sqlite3.connect(root / "memory/test.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE facts(value TEXT)")
    db.execute("INSERT INTO facts VALUES ('remember me')")
    db.commit()
    (root / "workspace").mkdir()
    (root / "workspace/notes.md").write_text("deliverable")
    (root / "credentials").mkdir()
    (root / "credentials/key").write_text("private-key")
    yield root
    db.close()


def test_snapshot_is_consistent_and_excludes_credentials_symlinks_and_weights(root, tmp_path):
    (root / "models").mkdir()
    (root / "models/weights").write_text("weights")
    (root / "workspace/escape").symlink_to(root / "credentials/key")
    dest = tmp_path / "backup.zip"
    archive.create(root, dest)
    manifest = archive.inspect(dest)
    assert set(manifest["files"]) == {"operator.json", "workspace/notes.md", "memory/test.db"}
    restored = tmp_path / "restored"
    archive.extract(dest, restored)
    with sqlite3.connect(restored / "memory/test.db") as db:
        assert db.execute("SELECT value FROM facts").fetchone()[0] == "remember me"
    assert (restored / "workspace/notes.md").read_text() == "deliverable"
    with pytest.raises(ValueError, match="already exists"):
        archive.extract(dest, restored)


@pytest.mark.parametrize("kind", ["traversal", "hash", "extra", "duplicate", "symlink"])
def test_corrupt_or_unsafe_archive_never_reaches_restore(root, tmp_path, kind):
    dest = tmp_path / "source.zip"
    archive.create(root, dest)
    with zipfile.ZipFile(dest) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(contents["manifest.json"])
    if kind == "traversal":
        contents["instance/../escape"] = b"bad"
        manifest["files"]["../escape"] = {"bytes": 3, "sha256": archive.digest(b"bad")}
    elif kind == "hash":
        contents["instance/workspace/notes.md"] = b"changed"
    elif kind == "extra":
        contents["surprise"] = b"bad"
    contents["manifest.json"] = json.dumps(manifest).encode()
    invalid = tmp_path / "invalid.zip"
    with zipfile.ZipFile(invalid, "w") as z:
        for name, data in contents.items():
            if kind == "symlink" and name == "instance/workspace/notes.md":
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o120777 << 16
                z.writestr(info, data)
            else:
                z.writestr(name, data)
        if kind == "duplicate":
            z.writestr("manifest.json", contents["manifest.json"])
    with pytest.raises(ValueError):
        archive.extract(invalid, tmp_path / "target")
    assert not (tmp_path / "target").exists()


def test_ui_upload_stages_restore_until_next_launch_and_preserves_recovery(
    root, tmp_path, monkeypatch
):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    app = Operator(root, background=False)
    from jaeger_agent.core.connection_config import Integration
    app.settings.integrations = [Integration(name="telegram", transport="telegram", token_env="BACKUP_TEST_TOKEN",
        enabled=True, receive_messages=True, allowed_users=["42"], allowed_channels=["42"], allowed_tools=["send_message"])]
    screen = SimpleNamespace(operator=app)
    created = answer(screen, "POST", "/api/backups/create", {})[1]
    blob = backups.file(root, created["id"]).read_bytes()
    uploaded = answer(
        screen,
        "POST",
        "/api/backups/upload",
        {"offset": 0, "data": base64.b64encode(blob).decode(), "finish": True},
    )[1]
    answer(screen, "POST", "/api/backups/restore", {"id": uploaded["id"]})
    (root / "workspace/notes.md").write_text("newer work")
    assert (root / "workspace/notes.md").read_text() == "newer work"
    app.close()
    other = Operator(root, background=False)
    try:
        assert (root / "workspace/notes.md").read_text() == "deliverable"
        recovery = next(tmp_path.glob("instance-before-restore-*"))
        assert (recovery / "workspace/notes.md").read_text() == "newer work"
        assert (root / "credentials/key").read_text() == "private-key"
        assert not other.settings.deepthink.enabled and not other.cadence.store.config()["enabled"]
        assert not other.settings.integrations[0].receive_messages
        assert not backups.pending(root).exists()
    finally:
        other.close()
