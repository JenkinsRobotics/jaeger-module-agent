"""Avatar packs as the library page lists them: what each pack says about itself, and its card picture.

    GET /packs               [{pack, name, version, description, author, license, card}], one row per readable pack
    GET /packs/<pack>/card   the pack's card picture
    GET /packs/<pack>/files  [{path, kind, bytes}] for every file in the pack; kind "" is listed and never served
    GET /packs/<pack>/file?path=   one picture, video, sound or text file of the pack

A pack's looks are routes/players.py (GET /looks). A pack that cannot be read is left out here and named there.
"""

import math
import re
from pathlib import Path

from ...core.parts import open_part
from ..replies import File

PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
KINDS = {
    **dict.fromkeys(PICTURES | {".bmp"}, "picture"),
    **dict.fromkeys((".mp4", ".webm", ".mov"), "video"),
    **dict.fromkeys((".wav", ".mp3", ".ogg"), "sound"),
    **dict.fromkeys((".yaml", ".yml", ".json", ".md", ".txt", ".mscript"), "text"),
    **dict.fromkeys((".glb", ".vrm", ".gltf"), "model"),
}
SERVED = {"picture", "video", "sound", "text"}  # code and models are named in the list and stay on disk


def files(folder):
    root, rows = folder.resolve(), []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        hidden = any(part.startswith(".") or part == "__pycache__" for part in relative.parts)
        if hidden or not path.is_file() or not path.resolve().is_relative_to(root):
            continue
        rows.append(
            {
                "path": relative.as_posix(),
                "kind": KINDS.get(path.suffix.lower(), ""),
                "bytes": path.stat().st_size,
            }
        )
    return rows


def served(folder, named):
    """A file of the pack the page may have, or None."""
    if not isinstance(named, str) or not named or named.startswith(("/", "~")) or "\\" in named:
        return None
    if any(part.startswith(".") or part == "__pycache__" for part in Path(named).parts):
        return None
    path = (folder / named).resolve()
    inside = path.is_relative_to(folder.resolve()) and path.is_file()
    if inside and any(part.startswith(".") for part in path.relative_to(folder.resolve()).parts):
        return None
    return path if inside and KINDS.get(path.suffix.lower()) in SERVED else None


def describe(folder):
    data = open_part("animation", "describe_pack", pack=folder)[0]
    profile = data["profiles"].get(data.get("default_profile")) or next(iter(data["profiles"].values()), {})
    return data, profile


def card(folder, profile):
    """The card's file, or None: only a picture inside the pack's own folder is ever served."""
    named = profile.get("card")
    if not isinstance(named, str) or not named:
        return None
    if any(part.startswith(".") or part == "__pycache__" for part in Path(named).parts):
        return None
    path = (folder / named).resolve()
    inside = path.is_relative_to(folder.resolve()) and path.is_file()
    if inside and any(part.startswith(".") for part in path.relative_to(folder.resolve()).parts):
        return None
    return path if inside and path.suffix.lower() in PICTURES else None


def listing(avatars):
    rows = []
    for manifest in sorted(avatars.glob("*/avatar.yaml")):
        try:
            data, profile = describe(manifest.parent)
        except (ValueError, OSError, KeyError):  # PackError is a ValueError; GET /looks gives the reason
            continue
        sheet = profile.get("character") or {}
        rows.append(
            {
                "pack": manifest.parent.name,
                "name": data.get("name") or data["avatar"],
                "version": str(data.get("version", "")),
                "description": data.get("description") or sheet.get("description") or "",
                "author": sheet.get("author") or "",
                "license": sheet.get("license") or "",
                "card": card(manifest.parent, profile) is not None,
                "role": (sheet.get("identity") or {}).get("role") or "",
                "default_representation": data.get("default_representation"),
                "default_profile": data.get("default_profile"),
                "traits": trait_summary(sheet),
            }
        )
    return rows


def trait_summary(sheet):
    """A card shows at most three strongest authored traits, never invented levels."""
    traits = sheet.get("traits", {})
    if not isinstance(traits, dict):
        return []
    values = [
        {"name": name, "value": round(value * 100)}
        for group in traits.values() if isinstance(group, dict)
        for name, value in group.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value) and 0 <= value <= 1
    ]
    return sorted(values, key=lambda item: -item["value"])[:3]


def answer(app, method, path, body):
    if method != "GET" or not (path == "/packs" or path.startswith("/packs/")):
        return None
    avatars = app.face.AVATARS
    if path == "/packs":
        return 200, listing(avatars)
    found = re.fullmatch(r"/packs/([a-z0-9][a-z0-9_-]*)/(card|files|file)", path)
    if not found or not (avatars / found[1] / "avatar.yaml").is_file():
        return 404, {"error": "No such pack"}
    folder = avatars / found[1]
    if found[2] == "files":
        return 200, files(folder)
    if found[2] == "file":
        wanted = served(folder, (body.get("?") or {}).get("path"))
        return (200, File(wanted)) if wanted else (404, {"error": "No such file in this pack"})
    try:
        picture = card(folder, describe(folder)[1])
    except (ValueError, OSError, KeyError):
        picture = None
    return (200, File(picture)) if picture else (404, {"error": "This pack has no card picture"})
