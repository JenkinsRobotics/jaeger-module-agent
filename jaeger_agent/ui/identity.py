"""Desktop identity providers, independent of menu layout and agent behavior.

Bundled icons are registered in static/identity/icons.json. Asset entries need
no frontend/native code. The avatar provider samples the existing public video
stream; it never starts a second renderer or imports a pack's executable code.
"""
from functools import lru_cache
import json
from pathlib import Path

ASSETS = Path(__file__).parent / "static/identity"


@lru_cache(maxsize=1)
def catalog():
    entries = json.loads((ASSETS / "icons.json").read_text())
    found = {}
    for entry in entries:
        key = entry["id"]
        if key in found or entry["provider"] not in {"asset", "pillbot", "avatar"}:
            raise ValueError(f"Invalid identity provider: {key}")
        for field in ("asset", "menu_asset", "inactive_asset"):
            if field in entry:
                asset = (ASSETS / entry[field]).resolve()
                if ASSETS.resolve() not in asset.parents or not asset.is_file():
                    raise ValueError(f"Invalid bundled icon asset: {key}")
        found[key] = entry
    return found


def choice(key, slot):
    item = catalog().get(key)
    if not item or slot not in item["slots"]:
        raise ValueError(f"Unknown {slot} icon: {key}")
    return item


def asset_path(key, slot="app", status="ready"):
    item = choice(key, slot)
    name = item.get("asset", "legacy-app.png")
    if slot == "menu":
        name = item.get("menu_asset", name)
        if status not in {"ready", "working", "starting"}:
            name = item.get("inactive_asset", name)
    return ASSETS / name


def image(operator, slot="app", key=None):
    key = key or getattr(operator.settings.appearance, slot + "_icon")
    if choice(key, slot)["provider"] == "avatar":
        picture = operator.avatar.thumbnail()
        if picture:
            return picture
    return asset_path(key, slot).read_bytes()
