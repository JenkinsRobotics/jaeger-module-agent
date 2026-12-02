"""Local model inventory shared by chat tools and the operator; never downloads."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
import threading

# Coordinates from JaegerAI v1.0.5's local-engine catalog.
DOWNLOADS = {
    "e4b": {"label": "Gemma 4 E4B", "repo": "unsloth/gemma-4-E4B-it-GGUF",
            "filename": "gemma-4-E4B-it-Q4_K_M.gguf", "size_gb": 5.0},
    "qwen3-1.7b": {"label": "Qwen 3 1.7B", "repo": "bartowski/Qwen_Qwen3-1.7B-GGUF",
                   "filename": "Qwen_Qwen3-1.7B-Q4_K_M.gguf", "size_gb": 1.2},
}
_lock = threading.RLock()


def cache_dir():
    return Path.home() / ".cache/jaeger/models"


def locations(root):
    path = Path(root) / "model_locations.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if not isinstance(data, list) or any(not isinstance(p, str) for p in data):
        raise ValueError("Invalid model_locations.json; expected a list of folders")
    return data


def change_location(root, action, path=""):
    if not isinstance(action, str) or not isinstance(path, str):
        raise ValueError("Use a folder path and add, remove or list")
    action = (action or "list").strip().lower()
    with _lock:
        dirs = locations(root)
        if action in {"list", "show"}:
            return {"ok": True, "extra_gguf_dirs": dirs}
        if action not in {"add", "remove", "rm", "delete"}:
            raise ValueError("Use add, remove or list")
        if not path.strip():
            raise ValueError("Choose a model folder")
        resolved = str(Path(path).expanduser().resolve())
        if action == "add":
            if not Path(resolved).is_dir():
                raise ValueError("The model folder does not exist")
            if resolved not in dirs:
                dirs.append(resolved)
        elif resolved in dirs:
            dirs.remove(resolved)
        else:
            raise ValueError("That folder is not registered")
        if len(dirs) > 32:
            raise ValueError("Use at most 32 model folders")
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=root, prefix=".model-locations-")
        try:
            with os.fdopen(fd, "w") as out:
                json.dump(dirs, out)
            os.replace(temp, root / "model_locations.json")
        finally:
            Path(temp).unlink(missing_ok=True)
        return {"ok": True, "extra_gguf_dirs": dirs}


def health(path):
    """Cheap format/truncation probe, not a full tensor checksum or load test."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            header = stream.read(24)
        valid = len(header) == 24 and header[:4] == b"GGUF" and int.from_bytes(header[4:8], "little") in {2, 3}
        return {"size_bytes": size, "health": "header_ok" if valid else "invalid_header"}
    except OSError:
        return {"size_bytes": 0, "health": "unreadable"}


def inventory(root, *, selected=""):
    from .policy import LLMS, LMSTUDIO
    found = {}

    def add(path):
        path = Path(path).expanduser().resolve()
        if path.suffix.lower() != ".gguf" or not path.is_file():
            return
        found[str(path)] = {"id": path.stem, "path": str(path), "source": "local", **health(path)}

    for choice in LLMS.values():
        add(choice.path)
    if selected:
        add(selected)
    examined = 0
    truncated = False
    # Bounded depth and entry count; do not follow directory symlinks.
    for folder in [cache_dir(), LMSTUDIO.parent, *map(Path, locations(root))]:
        for base, dirs, files in os.walk(folder, followlinks=False):
            examined += 1  # Include empty directories in the traversal budget.
            if examined > 10000:
                truncated = True
                break
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if len(Path(base).relative_to(folder).parts) >= 5:
                dirs[:] = []
            for name in sorted(files):
                examined += 1
                if examined > 10000:
                    truncated = True
                    break
                if name.lower().endswith(".gguf"):
                    add(Path(base) / name)
            if truncated:
                break
        if truncated:
            break
    registered = []
    for key, spec in DOWNLOADS.items():
        installed = next((r for r in found.values() if Path(r["path"]).name == spec["filename"] and r["health"] == "header_ok"), None)
        registered.append({"name": key, **spec, "downloaded": bool(installed),
                           "path": installed["path"] if installed else ""})
    return {"models": sorted(found.values(), key=lambda r: r["id"].lower()),
            "registered": registered, "extra_gguf_dirs": locations(root),
            "cache_dir": str(cache_dir()), "scan_truncated": truncated}
