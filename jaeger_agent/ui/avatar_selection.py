"""Apply a complete avatar package while retaining host-owned instance state."""

from pathlib import Path
from functools import lru_cache

from ..body.character import manner, who
from . import settings as config
from .robot import pack_document


def runtime_settings(settings):
    """Compose the selected persona/voice over the instance's standing settings."""
    avatar = settings.avatar
    if not avatar.apply_persona:
        return settings.agent, settings.voice
    folder = pack_document.folder_of(Path(avatar.library_dir).expanduser(), avatar.pack)
    document = pack_document.read(folder)["document"]
    profile = avatar.profile or document.get("default_profile")
    sheet = (document["profiles"].get(profile) or {}).get("character")
    if profile and sheet is None:
        raise ValueError("The selected avatar profile is no longer available")
    if not sheet:
        return settings.agent, settings.voice
    persona = who(sheet, sheet.get("name") or document["name"]) + "\n" + manner(sheet)
    prompt = "\n\n".join(filter(None, [settings.agent.system_prompt, persona]))
    voice = (sheet.get("identity") or {}).get("voice_id")
    return (
        settings.agent.model_copy(update={"system_prompt": prompt}),
        settings.voice.model_copy(update={"voice": voice})
        if avatar.use_voice and voice
        else settings.voice,
    )


@lru_cache(maxsize=32)
def _name(folder, profile, stamp):
    document = pack_document.read(Path(folder))["document"]
    sheet = (document["profiles"].get(profile or document.get("default_profile")) or {}).get(
        "character", {}
    )
    return sheet.get("name") or document["name"]


def display_name(settings):
    """Character-facing identity; the host's persistent instance name is unchanged."""
    avatar = settings.avatar
    if avatar.apply_persona:
        try:
            folder = pack_document.folder_of(Path(avatar.library_dir).expanduser(), avatar.pack)
            return _name(str(folder), avatar.profile, (folder / "avatar.yaml").stat().st_mtime_ns)
        except (OSError, ValueError, KeyError):
            pass
    return settings.robot_name


def select(screen, pack, values):
    """Select now or bind a startup default; never replace memory or permissions."""
    app = screen.operator
    folder = pack_document.folder_of(screen.face.AVATARS, pack)
    loaded = pack_document.read(folder)
    if values.get("revision") and values["revision"] != loaded["revision"]:
        raise pack_document.Conflict("Save or reload the avatar before selecting it")
    data = loaded["document"]
    profile = values.get("profile") or data.get("default_profile") or ""
    look = values.get("look") or data.get("default_representation") or ""
    if profile and profile not in data["profiles"]:
        raise ValueError("Choose an existing avatar profile")
    if look and look not in data["representations"]:
        raise ValueError("Choose an existing appearance")
    if not profile and not look:
        raise ValueError("This pack has no character or appearance")
    with screen.lock, app.lock:
        app._idle()
        candidate = app.settings.model_copy(deep=True)
        candidate.avatar_default = candidate.avatar_default or candidate.avatar.model_copy(
            deep=True
        )
        candidate.avatar = config.AvatarSettings.model_validate(
            {
                **candidate.avatar.model_dump(),
                "pack": pack,
                "profile": profile,
                "representation": look,
                "enabled": bool(look),
                "apply_persona": True,
                "use_voice": True,
            }
        )
        if look:
            screen.choice.body_request(f"{pack}/{look}", screen.settings["stream"])
        runtime_settings(candidate)  # validate before saving or touching the current avatar
        if values.get("make_default") is True or candidate.app.remember_avatar:
            candidate.avatar_default = candidate.avatar.model_copy(deep=True)
        # Selecting a pack does not implicitly start a stopped language model.
        was_running = app.runtime is not None
        config.save(app.settings_path, candidate)
        app.settings = candidate
        app.avatar.close()  # reload authored changes even when the look ID is unchanged
        app.avatar.configure(candidate.avatar)
        screen.sync_avatar(candidate.avatar)
        app.emit("settings")
        result = app.start() if was_running else {"ok": True}
        return {
            **result,
            "selected": pack,
            "profile": profile,
            "look": look,
            "default": candidate.avatar_default.pack,
            "remembered": candidate.avatar_default == candidate.avatar,
        }
