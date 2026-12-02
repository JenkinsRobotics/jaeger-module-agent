"""A robot project: the folder an app such as Mochi runs Jaeger Agent from, with its avatars/, assets/, scenes/
and avatar.toml.

    python -m jaeger_agent.ui.desktop --project . --state-dir .mochi/agent --port 8795 --name Mochi

--title names the windows alone, for an app (Jaeger Avatar) whose own name is not its robot's.

The robot pages then show the project's own packs, assets, scenes and panel settings. A new state folder starts
with the project's name and avatar; after that first run Settings owns them and nothing here is read again.
"""

import tomllib
from pathlib import Path

from . import settings as config


def first_settings(project, name=None):
    """What a new state folder starts with: the project's packs, the avatar its avatar.toml names, and its name."""
    project = Path(project).expanduser().resolve()
    start = config.Settings().model_dump()
    if name:
        start["robot_name"] = name
    avatars = project / "avatars"
    if avatars.is_dir():
        start["avatar"]["library_dir"] = str(avatars)
        manifest = project / "avatar.toml"
        table = tomllib.loads(manifest.read_text()) if manifest.is_file() else {}
        pack, _, look = str(table.get("config", {}).get("player", {}).get("avatar") or "").partition("/")
        if pack:
            start["avatar"]["pack"] = pack
            start["avatar"]["representation"] = look or default_look(avatars / pack)
    return config.Settings.model_validate(start)


def default_look(folder):
    """The look a pack wears when none is named, or "" for the engine to choose."""
    import yaml

    try:
        return str(yaml.safe_load((folder / "avatar.yaml").read_text()).get("default_representation") or "")
    except (OSError, ValueError, AttributeError):  # the avatar page names an unreadable pack; starting does not fail on it
        return ""


def seed(state, project, name=None):
    """Write the first settings of a new state folder. An existing one is left as the person set it."""
    path = Path(state).expanduser().resolve() / "operator.json"
    if not path.exists():
        config.save(path, first_settings(project, name))
