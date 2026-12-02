"""Non-destructive personal-install migration into a new Agent state directory."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import shlex
import sys

from ..core import instance_archive
from . import legacy_settings, settings


def source_instance(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Choose the old installation or instance folder")
    source = Path(value).expanduser().resolve()
    instances = source / ".jaeger_os" / "instances"
    if instances.is_dir():
        active = source / ".jaeger_os" / "active_instance"
        name = active.read_text().strip() if active.is_file() else "default"
        if not name or Path(name).name != name or name in {".", ".."}:
            raise ValueError("Choose the instance folder directly")
        source = (instances / name).resolve()
        if not source.is_relative_to(instances.resolve()):
            raise ValueError("Instance must be inside the installation")
    if not (source / "identity.yaml").is_file() or not (source / "config.yaml").is_file():
        raise ValueError("This is not a legacy instance: identity.yaml and config.yaml are required")
    if any((source / name).is_symlink() for name in ("identity.yaml", "config.yaml", "active_character")):
        raise ValueError("Legacy identity and configuration must be regular files inside the instance")
    if (source / "operator.json").exists():
        raise ValueError("This instance already uses Jaeger Agent settings; use Backups to copy or restore it")
    return source


def signature(source):
    digest = hashlib.sha256()
    for name in ("identity.yaml", "config.yaml", "active_character"):
        path = source / name
        digest.update(name.encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def preview(value, avatar_library=None):
    source = source_instance(value)
    migrated, notes = legacy_settings.settings_for(source, avatar_library)
    return {"source": str(source), "fingerprint": signature(source), "name": migrated.robot_name,
            "avatar": migrated.avatar.pack, "provider": migrated.agent.provider,
            "connections": [c.name for c in migrated.integrations], "notes": notes,
            "credential_count": len([p for p in (source / "credentials").glob("*") if p.is_file() and not p.is_symlink()]),
            "suggested_destination": str(source.parent / (source.name + "-agent"))}


def prepare(values, avatar_library=None):
    source = source_instance(values.get("source"))
    if values.get("fingerprint") != signature(source):
        raise ValueError("Legacy settings changed; review the migration again")
    value = values.get("destination")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Choose a new destination folder")
    target = Path(value).expanduser().resolve()
    if target.exists() or target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("Destination must be a new folder outside the original instance")
    if type(values.get("credentials", False)) is not bool:
        raise ValueError("Choose whether to copy credentials")
    target.parent.mkdir(parents=True, exist_ok=True)
    # The archive helper snapshots SQLite through its backup API, excluding
    # caches, model weights, symlinks and VCS internals. Nothing executes from source.
    with tempfile.TemporaryDirectory(prefix=".jaeger-upgrade-", dir=target.parent) as temporary:
        temporary = Path(temporary)
        archive = temporary / "instance.zip"
        instance_archive.create(source, archive, credentials=values.get("credentials", False))
        stage = temporary / "instance"
        instance_archive.extract(archive, stage, require_settings=False)
        if values["fingerprint"] != signature(source):
            raise ValueError("Legacy settings changed during the copy; review again")
        migrated, notes = legacy_settings.settings_for(source, avatar_library)
        if values["fingerprint"] != signature(source) or signature(stage) != signature(source):
            raise ValueError("Legacy settings changed during the copy; review again")
        settings.save(stage / "operator.json", migrated)
        legacy_settings.check_memory(stage)
        conversations = legacy_settings.import_chats(stage)
        report = {"source": str(source), "destination": str(target), "conversations": conversations,
                  "credentials_copied": values.get("credentials", False), "notes": notes}
        (stage / "upgrade-report.json").write_text(json.dumps(report, indent=2))
        if target.exists():
            raise ValueError("Destination was created by another process; choose another folder")
        target.mkdir(mode=0o700)  # exclusive creation; never merge into another instance
        try:
            for entry in stage.iterdir():
                entry.rename(target / entry.name)
        except BaseException:
            shutil.rmtree(target)
            raise
    command = shlex.join(["env", f"PYTHONPATH={Path(__file__).resolve().parents[2]}", sys.executable,
                          "-m", "jaeger_agent.ui.desktop", "--state-dir", str(target), "--port", "8796"])
    return {"ok": True, **report, "launch_command": command}
