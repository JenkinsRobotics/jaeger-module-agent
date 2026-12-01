"""Assets: this project's own files the engine plays, apart from avatar packs.

    GET /assets                 [{path, kind, name, bytes}] for everything under assets/ and scenes/ a player can open
    GET /assets/file?path=      one of those files as it is (a picture for the page to show)

Playing one is a virtual player: POST /players {look: "asset:<path>"} (routes/players.py).
"""

from ..replies import File

KINDS = {
    ".py": "math",
    ".gif": "gif",
    ".png": "picture",
    ".jpg": "picture",
    ".jpeg": "picture",
    ".webp": "picture",
    ".bmp": "picture",
    ".mp4": "video",
    ".webm": "video",
    ".mov": "video",
    ".mscript": "mscript",
    ".json": "data",
}
SKIP = {"__pycache__", "reference for future", "icons", "skins", "c"}


def listing(face):
    root = face.project_root()
    rows = []
    for top in ("assets", "scenes"):
        for path in sorted((root / top).rglob("*")):
            relative = path.relative_to(root)
            if (
                not path.resolve().is_relative_to(root.resolve())
                or not path.is_file()
                or path.suffix.lower() not in KINDS
                or SKIP & set(relative.parts)
                or path.name.startswith(".")
            ):
                continue
            kind = (
                "bitmap"
                if relative.parts[:2] == ("assets", "bitmaps")
                else KINDS[path.suffix.lower()]
            )
            if kind == "data":  # a .json that is not a bitmap is engine data, not something to play
                continue
            rows.append(
                {
                    "path": relative.as_posix(),
                    "kind": kind,
                    "name": path.stem.replace("_", " "),
                    "bytes": path.stat().st_size,
                }
            )
    return rows


def answer(app, method, path, body):
    if method != "GET" or not (path == "/assets" or path == "/assets/file"):
        return None
    if path == "/assets":
        return 200, listing(app.face)
    try:
        return 200, File(app.face.asset_path(body["?"].get("path", "")))
    except ValueError as exc:
        return 404, {"error": str(exc)}
