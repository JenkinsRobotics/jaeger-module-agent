"""Editable avatar/v1 documents; validate in isolation and replace only the root manifest."""

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import threading

import yaml

from ...core.parts import open_part
from .settings import atomic_write

_lock = threading.RLock()


class Conflict(ValueError):
    pass


def folder_of(root, name):
    root = Path(root).resolve()
    folder = root / name
    manifest = folder / "avatar.yaml"
    if not folder.resolve().is_relative_to(root) or not manifest.is_file():
        raise ValueError("No such avatar pack")
    if manifest.is_symlink():
        raise ValueError("The canonical avatar.yaml must be a regular file")
    return folder


def read(folder):
    with _lock:
        raw = (folder / "avatar.yaml").read_bytes()
        data = open_part("animation", "describe_pack", pack=folder)[0]
        return {"document": data, "revision": hashlib.sha256(raw).hexdigest()}


def check_traits(data):
    for profile in data.get("profiles", {}).values():
        sheet = profile.get("character", {})
        for key in ("name", "description", "author", "license"):
            if key in sheet and not isinstance(sheet[key], str):
                raise ValueError(f"Character {key} must be text")
        for section, keys in (("identity", ("role", "voice_tone", "voice_id")),
                              ("prompt", ("soul", "backstory", "custom_instructions"))):
            for key in keys:
                if key in sheet.get(section, {}) and not isinstance(sheet[section][key], str):
                    raise ValueError(f"{section}.{key} must be text")
        lists = [sheet.get("prompt", {}).get("speech_patterns", [])]
        lists.extend(sheet.get("lore", {}).values())
        if any(not isinstance(v, list) or any(not isinstance(s, str) for s in v) for v in lists):
            raise ValueError("Speech patterns and lore must be lists of text")
        traits = sheet.get("traits", {})
        if not isinstance(traits, dict):
            raise ValueError("Traits must be grouped mappings of values from 0 to 1")
        for group in traits.values():
            if not isinstance(group, dict) or any(
                isinstance(v, bool) or not isinstance(v, (int, float))
                or not math.isfinite(v) or not 0 <= v <= 1 for v in group.values()
            ):
                raise ValueError("Trait values must be numbers from 0 to 1")


def _link(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def save(folder, candidate, revision, backups, *, check_only=False):
    if not isinstance(candidate, dict):
        raise ValueError("Expected a pack document")
    if len(json.dumps(candidate, allow_nan=False).encode()) > 400_000:
        raise ValueError("Pack document is too large")
    with _lock:
        current = read(folder)
        if revision != current["revision"]:
            raise Conflict("This pack changed since you opened it. Reload before saving.")
        for key in ("schema", "avatar", "sources"):
            if candidate.get(key) != current["document"].get(key):
                raise ValueError(f"{key} is preserved by the character editor")
        # Never expose a draft to a live renderer. Assets are linked, never written.
        with tempfile.TemporaryDirectory(prefix="jaeger-pack-") as scratch:
            stage = Path(scratch) / folder.name
            shutil.copytree(folder, stage, copy_function=_link, symlinks=True,
                            ignore=shutil.ignore_patterns(".*", "__pycache__", "avatar.yaml"))
            text = yaml.safe_dump(candidate, sort_keys=False, allow_unicode=True)
            (stage / "avatar.yaml").write_text(text, encoding="utf-8")
            checked = open_part("animation", "describe_pack", pack=stage)[0]
            check_traits(checked)
        yaml_bytes(folder, current["revision"])
        if check_only:
            return {"document": checked, "revision": current["revision"]}
        backups = Path(backups) / folder.name
        backups.mkdir(parents=True, exist_ok=True)
        original = (folder / "avatar.yaml").read_text(encoding="utf-8")
        atomic_write(backups / f"{current['revision']}.yaml", original)
        atomic_write(folder / "avatar.yaml", text)
        return read(folder)


def yaml_bytes(folder, revision):
    raw = (folder / "avatar.yaml").read_bytes()
    if hashlib.sha256(raw).hexdigest() != revision:
        raise Conflict("This pack changed while it was being validated. Reload before saving.")
    return raw
