"""Project settings: manifest [config.*] tables overlaid with validated instance edits.

    settings = SettingsStore(manifest, file).load()  # {'player': {'avatar': ...}, 'stream': {...}, 'players': {...}, 'panel': {...}}
    SettingsStore(manifest, file).save({'stream': {'width': 256}})          # checked, then kept in .mochi/settings.json; used from the next start

The file holds only what the app's Settings page may change. Anything else in a request is refused by name.
"""

import json
import tomllib
from pathlib import Path

ORDERS = ("RGB", "GRB", "BGR", "RBG", "GBR", "BRG")
def whole(low, high):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def number(low, high):
    return lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high


# What may be changed, and what a value must be.
ALLOWED = {
    "player": {"avatar": lambda v: isinstance(v, str) and len(v) <= 80},
    "stream": {
        "width": whole(32, 1024),
        "height": whole(32, 1024),
        "fps": whole(1, 60),
        "gpu": lambda v: v in ("webgpu", "webgl"),
    },
    "players": {"most": whole(1, 8)},
    "panel": {
        "width": whole(1, 1024),
        "height": whole(1, 1024),
        "fps": whole(1, 60),
        "brightness": number(0, 1),
        "gamma": number(0.5, 4),
        "order": lambda v: v in ORDERS,
        "rotate": lambda v: v in (0, 90, 180, 270),
        "flip": lambda v: isinstance(v, bool),
    },
}


def check(changes):
    if not isinstance(changes, dict):
        raise ValueError("Settings are sent as tables of values")
    for table, values in changes.items():
        if table not in ALLOWED or not isinstance(values, dict):
            raise ValueError(f"There is no settings table {table!r}")
        for key, value in values.items():
            if key not in ALLOWED[table]:
                raise ValueError(f"{table} has no setting {key!r}")
            if not ALLOWED[table][key](value):
                raise ValueError(f"{table}.{key} cannot be {value!r}")
    return changes


def saved(file):
    try:
        return check(json.loads(file.read_text()))
    except (OSError, ValueError):
        return {}  # no file yet, or one that no longer passes: the manifest's values stand


def load(manifest, file):
    config = (
        tomllib.loads(Path(manifest).read_text()).get("config", {})
        if manifest and Path(manifest).is_file()
        else {}
    )
    merged = {table: {**DEFAULTS[table], **config.get(table, {})} for table in ALLOWED}
    check(merged)
    for table, values in saved(file).items():
        merged[table].update(values)
    return merged


def save(changes, file):
    kept = saved(file)
    for table, values in check(changes).items():
        kept.setdefault(table, {}).update(values)
    file.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(file, json.dumps(kept, indent=2) + "\n")
    return kept


DEFAULTS = {
    "player": {"avatar": ""},
    "stream": {"width": 512, "height": 512, "fps": 30, "gpu": "webgpu"},
    "players": {"most": 4},
    "panel": {
        "width": 64,
        "height": 64,
        "fps": 30,
        "brightness": 1.0,
        "gamma": 1.0,
        "order": "RGB",
        "rotate": 0,
        "flip": False,
    },
}


def atomic_write(path, text):
    import os
    import tempfile

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class SettingsStore:
    def __init__(self, manifest, file):
        self.manifest, self.file = manifest, Path(file)

    def load(self):
        return load(self.manifest, self.file)

    def save(self, changes):
        return save(changes, self.file)
