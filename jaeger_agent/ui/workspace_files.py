"""The agent's workspace folder for the screen: what files are in it, and the text of one of them."""
from pathlib import Path

MOST = 500                 # files listed, newest first
LARGEST = 200_000          # bytes of one file shown


def listing(root: Path) -> list[dict]:
    """Files under the workspace, newest first. Links are not followed out of it."""
    root = root.resolve()
    rows = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        stat = path.stat()
        rows.append({"path": path.relative_to(root).as_posix(), "size": stat.st_size, "modified": stat.st_mtime})
    return sorted(rows, key=lambda row: -row["modified"])[:MOST]


def read(root: Path, name: str) -> dict:
    """One file's text. Raises ValueError for a path outside the workspace, a missing file or one that is not text."""
    root = root.resolve()
    path = (root / name).resolve()
    if not name or not path.is_relative_to(root) or not path.is_file():
        raise ValueError("No such file in the workspace")
    data = path.read_bytes()[:LARGEST + 1]
    try:
        text = data[:LARGEST].decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("This file is not text; open it from the workspace folder") from None
    return {"path": path.relative_to(root).as_posix(), "text": text, "cut": len(data) > LARGEST}
