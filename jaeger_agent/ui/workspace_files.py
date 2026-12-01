"""Files shared by the robot's primary agent and its operator, under one workspace."""
import codecs
from hashlib import sha256
import os
from pathlib import Path
import tempfile
import threading

MOST = 500
LARGEST = 200_000
_LOCK = threading.RLock()


def resolve(root: Path, name: str) -> Path:
    """Resolve a relative file name; never follow a link, including a parent link."""
    root = root.resolve()
    if not isinstance(name, str) or not name or '\x00' in name:
        raise ValueError("Choose a workspace file name")
    relative = Path(name)
    if relative.is_absolute() or any(p in {'.', '..'} for p in relative.parts) or not relative.parts:
        raise ValueError("Use a relative path inside the workspace")
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Workspace links cannot be opened or changed")
    if path == root or not path.resolve().is_relative_to(root):
        raise ValueError("Path is outside the workspace")
    return path


def listing(root: Path) -> list[dict]:
    root = root.resolve()
    rows = []
    for directory, folders, files in os.walk(root, followlinks=False):
        folders[:] = [f for f in folders if not (Path(directory) / f).is_symlink()]
        for name in files:
            path = Path(directory) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                rows.append({"path": path.relative_to(root).as_posix(), "size": stat.st_size, "modified": stat.st_mtime})
            except FileNotFoundError:  # an agent can finish/rename a file during a refresh
                continue
    return sorted(rows, key=lambda row: -row["modified"])[:MOST]


def read(root: Path, name: str) -> dict:
    path = resolve(root, name)
    if not path.is_file():
        raise ValueError("No such file in the workspace")
    with path.open('rb') as stream:
        data = stream.read(LARGEST + 1)
    cut = len(data) > LARGEST
    try:
        # A truncated UTF-8 character at the boundary is safe to omit in a preview.
        text = codecs.getincrementaldecoder("utf-8")().decode(data[:LARGEST], final=not cut)
        if '\x00' in text:
            raise ValueError("Use Download to open this file in its own application")
    except UnicodeDecodeError:
        raise ValueError("Use Download to open this file in its own application") from None
    return {"path": path.relative_to(root.resolve()).as_posix(), "text": text, "cut": cut,
            "revision": None if cut else sha256(data).hexdigest()}


def write(root: Path, name: str, text: str, revision=None) -> dict:
    if not isinstance(text, str) or len(text.encode('utf-8')) > LARGEST or '\x00' in text:
        raise ValueError("Text files can contain up to 200 KB of UTF-8 text")
    with _LOCK:
        path = resolve(root, name)
        if path.exists():
            if not path.is_file() or path.stat().st_size > LARGEST:
                raise ValueError("This file cannot be edited here")
            if revision is None or sha256(path.read_bytes()).hexdigest() != revision:
                raise ValueError("This file changed or already exists. Reopen it before saving.")
        elif revision is not None:
            raise ValueError("This file was moved or removed. Save it with a new name.")
        path.parent.mkdir(parents=True, exist_ok=True)
        resolve(root, name)  # recheck newly created parents
        if revision is None:
            with path.open('x', encoding='utf-8') as stream:
                stream.write(text)
        else:
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.edit-', delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(text)
                temporary.chmod(path.stat().st_mode & 0o777)
                temporary.replace(path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return read(root, name)
