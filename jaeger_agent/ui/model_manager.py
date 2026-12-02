"""Download progress owned by the operator, separate from primary chat turns."""
import threading
from ..core import model_catalog, model_download


class ModelManager:
    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.job = None
        self.closed = False

    def snapshot(self, selected=""):
        result = model_catalog.inventory(self.root, selected=selected)
        with self.lock:
            result["download"] = dict(self.job) if self.job else None
        return result

    def start(self, name):
        if not isinstance(name, str) or name not in model_catalog.DOWNLOADS:
            raise ValueError("Choose a model from the download catalog")
        with self.lock:
            if self.closed:
                raise ValueError("The model manager is closed")
            if self.thread and self.thread.is_alive():
                raise ValueError("A model download is already running")
            self.cancel = threading.Event()
            self.job = {"name": name, "status": "downloading", "received": 0, "total": 0}
            self.thread = threading.Thread(target=self._run, args=(name,), daemon=True, name="model-download")
            self.thread.start()
            return dict(self.job)

    def _run(self, name):
        def progress(received, total):
            with self.lock:
                self.job.update(received=received, total=total)
        try:
            result = model_download.download(name, cancel=self.cancel, progress=progress)
            with self.lock:
                self.job.update(status="completed", path=result["path"])
        except InterruptedError:
            with self.lock:
                self.job.update(status="cancelled")
        except Exception as exc:
            with self.lock:
                self.job.update(status="failed", error=str(exc))

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel.set()
        if self.thread:
            self.thread.join(timeout=1)
