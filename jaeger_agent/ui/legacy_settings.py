"""Map the old personal-install settings without importing its executable code."""
from pathlib import Path
import sqlite3

import yaml

from .settings import Settings


def mapping(path):
    data = yaml.safe_load(path.read_text()) if path.is_file() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a mapping")
    return data


def settings_for(source, avatar_library=None):
    old, identity = mapping(source / "config.yaml"), mapping(source / "identity.yaml")
    settings = Settings()
    if avatar_library:
        settings.avatar.library_dir = str(Path(avatar_library).expanduser().resolve())
    notes = ["Legacy files remain in the copy. Review hardware, permissions and custom plugins before starting work.",
             "Microphone, schedules, Deep Think and messaging listeners start off in the migrated instance."]
    settings.robot_name = str(identity.get("name") or old.get("instance_name") or source.name)
    settings.agent.system_prompt = "\n\n".join(str(identity[key]) for key in ("role", "personality", "voice_tone") if identity.get(key))
    if identity.get("voice_id"):
        settings.voice.voice = str(identity["voice_id"])
    settings.avatar.use_voice = False
    model = old.get("model") or {}
    aliases = {}
    for field in ("model_path", "max_tokens", "ctx", "gpu_layers", "threads", "n_batch", "n_ubatch", "flash_attn"):
        target = aliases.get(field, field)
        if field in model and target in type(settings.agent).model_fields:
            setattr(settings.agent, target, model[field])
    backend = model.get("backend", "llama_cpp")
    settings.agent.provider = {"llama": "llama_cpp", "gguf": "llama_cpp"}.get(backend, backend)
    external = old.get("external_model") or {}
    if external.get("enabled"):
        for field in ("provider", "base_url", "model", "max_tokens", "timeout_s"):
            if field in external and field in type(settings.agent).model_fields:
                setattr(settings.agent, field, external[field])
        settings.agent.api_key_env = external.get("api_key_credential") or external.get("api_key_env") or ""
    if settings.agent.model_path and not external.get("enabled"):
        model_path = Path(settings.agent.model_path).expanduser()
        if not model_path.is_absolute():
            model_path = source / model_path
        settings.agent.model_path = str(model_path.resolve())
        settings.agent.model = model_path.stem
        if not model_path.is_file():
            notes.append("The saved model path is unavailable; select an installed model before starting.")
    display = old.get("display") or {}
    settings.app.show_chat_activity = bool(display.get("show_tool_activity", False))
    active = source / "active_character"
    pack = active.read_text().strip() if active.is_file() else ""
    if pack and not any(c in pack for c in ("/", "\\", ".")):
        folder = Path(settings.avatar.library_dir) / pack
        if (folder / "avatar.yaml").is_file():
            from .project import default_look
            settings.avatar.pack, settings.avatar.representation = pack, default_look(folder)
        else:
            notes.append(f"Avatar {pack} was preserved in legacy data; select or import its avatar pack in the new app.")
    from ..core.connection_config import Integration
    for transport, token_env in (("telegram", "TELEGRAM_BOT_TOKEN"), ("discord", "DISCORD_BOT_TOKEN"), ("homeassistant", "HASS_TOKEN" if (source / "credentials" / "HASS_TOKEN").is_file() else "HOME_ASSISTANT_TOKEN")):
        credential = source / "credentials" / token_env
        if not credential.is_file() or credential.is_symlink():
            continue
        args = dict(name=transport, preset=transport, transport=transport, token_env=token_env)
        if transport == "homeassistant":
            url_file = source / "credentials" / "HASS_URL"
            args["url"] = url_file.read_text().strip() if url_file.is_file() and not url_file.is_symlink() else "http://homeassistant.local:8123"
        # Preserve recipient IDs, but never import implicit owner grants or autostart.
        for name, field in (("TELEGRAM_ALLOWED_CHAT_IDS", "allowed_channels"), ("DISCORD_ALLOWED_USER_IDS", "allowed_users")):
            path = source / "credentials" / name
            if name.startswith(transport.upper()) and path.is_file() and not path.is_symlink():
                values = path.read_text().strip().split(",")
                args[field] = [value.strip() for value in values if value.strip()]
        try:
            settings.integrations.append(Integration(**args))
        except ValueError:
            if transport == "homeassistant":
                args["url"] = "http://homeassistant.local:8123"
            notes.append(f"Review the legacy {transport} IDs in Plugins & integrations.")
            settings.integrations.append(Integration(**{k: v for k, v in args.items() if not k.startswith("allowed_")}))
    return Settings.model_validate(settings.model_dump()), notes


def check_memory(root):
    """Reject corrupt/newer native stores without rebinding the running app."""
    source = root / "memory" / "state.db"
    if not source.is_file():
        return
    from ..memory.sqlite_store import SCHEMA_VERSION
    db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("The legacy memory database needs repair")
        exists = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'").fetchone()
        if exists:
            row = db.execute("SELECT version FROM schema_version WHERE id=1").fetchone()
            if row and int(row[0]) > SCHEMA_VERSION:
                raise ValueError("This memory database needs a newer Agent version")
    except sqlite3.DatabaseError as exc:
        raise ValueError("The legacy memory database is not supported; the original remains unchanged") from exc
    finally:
        db.close()


def import_chats(root):
    """Keep old databases intact; make their text conversations visible in the new UI."""
    source = root / "memory" / "sessions.db"
    if not source.is_file():
        return 0
    from ..core.runtime_store import RuntimeStore
    db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    target = RuntimeStore(root / "memory" / "runtime.sqlite3")
    count = 0
    try:
        for session in db.execute("SELECT id,title FROM sessions"):
            key = "legacy-" + str(session["id"])
            target.add_conversation(key)
            target.update_conversation(key, name=session["title"] or "Imported chat")
            rows = list(db.execute("SELECT role,text FROM messages WHERE session_id=? ORDER BY id", (session["id"],)))
            messages, user = [], ""
            for row in rows:
                if row["role"] not in {"user", "assistant"}:
                    continue
                text = str(row["text"] or "")
                messages.append({"role": row["role"], "content": text})
                if row["role"] == "user":
                    if user:
                        target.record(key, user, "", "interrupted")
                    user = text
                elif user:
                    target.record(key, user, text, "completed")
                    user = ""
            if user:
                target.record(key, user, "", "interrupted")
            target.save(key, messages)
            count += 1
    except sqlite3.DatabaseError as exc:
        raise ValueError("The legacy chat database is not a supported schema; the original remains unchanged") from exc
    finally:
        target.close()
        db.close()
    return count
