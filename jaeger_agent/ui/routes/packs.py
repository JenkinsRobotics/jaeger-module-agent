"""Avatar packs as the library page lists them: what each pack says about itself, and its card picture.

    GET /packs               [{pack, name, version, description, author, license, card}], one row per readable pack
    GET /packs/<pack>/card   the pack's card picture

A pack's looks are routes/players.py (GET /looks). A pack that cannot be read is left out here and named there.
"""

import re

from ...core.parts import open_part
from ..replies import File

PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def describe(folder):
    data = open_part("animation", "describe_pack", pack=folder)[0]
    profile = data["profiles"].get(data.get("default_profile")) or next(iter(data["profiles"].values()), {})
    return data, profile


def card(folder, profile):
    """The card's file, or None: only a picture inside the pack's own folder is ever served."""
    named = profile.get("card")
    if not isinstance(named, str) or not named:
        return None
    path = (folder / named).resolve()
    inside = path.is_relative_to(folder.resolve()) and path.is_file()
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
            }
        )
    return rows


def answer(app, method, path, body):
    if method != "GET" or not (path == "/packs" or path.startswith("/packs/")):
        return None
    avatars = app.face.AVATARS
    if path == "/packs":
        return 200, listing(avatars)
    found = re.fullmatch(r"/packs/([a-z0-9][a-z0-9_-]*)/card", path)
    if not found or not (avatars / found[1] / "avatar.yaml").is_file():
        return 404, {"error": "No such pack"}
    try:
        picture = card(avatars / found[1], describe(avatars / found[1])[1])
    except (ValueError, OSError, KeyError):
        picture = None
    return (200, File(picture)) if picture else (404, {"error": "This pack has no card picture"})
