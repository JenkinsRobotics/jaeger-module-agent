"""What a route may answer with besides JSON (routes/__init__.py)."""
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class Stream:
    """Bytes that keep coming until the reader leaves or the chunks end (a video stream, in wire frames)."""
    chunks: Iterable[bytes]
    kind: str = "application/octet-stream"


@dataclass
class File:
    """A file from disk. The route has already checked the path is one the page may have."""
    path: Path
    kind: str = ""          # empty: told from the file's name


@dataclass
class Bytes:
    data: bytes
    kind: str = "application/octet-stream"
