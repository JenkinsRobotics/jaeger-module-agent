"""Cancellable, atomic downloads of catalogued GGUF weights only."""
import os
from pathlib import Path
import shutil
import tempfile
import threading
import requests
from .cancellation import current_cancellation
from .model_catalog import DOWNLOADS, cache_dir, health

_download_lock = threading.Lock()


def download(name, *, cancel=None, progress=None):
    spec = DOWNLOADS.get(name)
    if spec is None:
        raise ValueError("Unknown model; use list_models for download names")
    cancel = cancel or current_cancellation()
    if not _download_lock.acquire(blocking=False):
        raise ValueError("A model download is already running")
    temp = None
    try:
        directory = cache_dir()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / spec["filename"]
        if target.exists() and health(target)["health"] == "header_ok":
            return {"ok": True, "model": name, "path": str(target), "cached": True}
        url = f'https://huggingface.co/{spec["repo"]}/resolve/main/{spec["filename"]}'
        with requests.get(url, stream=True, timeout=(15, 20)) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length", 0))
            limit = 20 * 1024**3
            required = total or int(spec["size_gb"] * 1024**3)
            if required > limit or shutil.disk_usage(directory).free < required + 512 * 1024**2:
                raise ValueError("Not enough disk space for this model")
            fd, temp = tempfile.mkstemp(prefix=".download-", suffix=".partial", dir=directory)
            received = 0
            with os.fdopen(fd, "wb") as out:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError("Model download cancelled")
                    if not chunk:
                        continue
                    received += len(chunk)
                    if received > limit:
                        raise ValueError("Model exceeds the download size limit")
                    out.write(chunk)
                    if progress:
                        progress(received, total)
                out.flush()
                os.fsync(out.fileno())
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Model download cancelled")
            if (total and received != total) or health(Path(temp))["health"] != "header_ok":
                raise ValueError("Incomplete or invalid GGUF download")
            os.replace(temp, target)
            return {"ok": True, "model": name, "path": str(target), "size_bytes": received}
    finally:
        if temp:
            Path(temp).unlink(missing_ok=True)
        _download_lock.release()
