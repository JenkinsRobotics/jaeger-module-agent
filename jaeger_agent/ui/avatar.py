"""Presentation adapter for jaeger-animation's public avatar body API.

Packs/renderers stay in their owning modules. Selecting a look changes no
agent identity, memory, permissions, or model. Audio is played by the existing
speech engine; this adapter follows its PCM envelope without replaying it.
"""
from pathlib import Path
import queue
import threading
import time
from urllib.parse import urlencode


class AvatarView:
    def __init__(self, settings):
        self.settings = settings
        self.body = None
        self.preview = None
        self.url = self.renderer_url = self.error = ""
        self.lock = threading.RLock()
        self.generation = 0
        self.closed = False
        self.clips = queue.Queue(maxsize=8)
        self.worker = threading.Thread(target=self._mouth, daemon=True, name="avatar-envelope")
        self.worker.start()

    def configure(self, settings):
        with self.lock:
            if settings == self.settings and not self.error:
                return
            self.stop()
            if self.body:
                self.body.close()
            self.body = None
            self.url = self.renderer_url = self.error = ""
            self.settings = settings

    def catalog(self):
        if not self.settings.library_dir:
            return []
        import yaml
        root = Path(self.settings.library_dir).expanduser().resolve()
        result = []
        for path in sorted(root.glob("*/avatar.yaml"))[:200]:
            if root not in path.resolve().parents:
                continue
            try:
                pack = yaml.safe_load(path.read_text())
                if not isinstance(pack, dict) or not isinstance(pack.get("representations"), dict):
                    continue
                result.append({"id": path.parent.name, "name": pack.get("name", path.parent.name),
                               "representations": list(pack.get("representations", {})),
                               "labels": {key: rep.get("name", key) for key, rep in pack["representations"].items() if isinstance(rep, dict)},
                               "default_representation": pack.get("default_representation", "")})
            except (OSError, ValueError, yaml.YAMLError):
                continue
        return result

    def snapshot(self):
        with self.lock:
            if self.settings.enabled and self.settings.library_dir and not self.body and not self.error:
                try:
                    from ..core.parts import open_part
                    root = Path(self.settings.library_dir).expanduser().resolve()
                    pack = (root / self.settings.pack).resolve()
                    if root not in pack.parents:
                        raise ValueError("Pack must be inside the selected avatar library")
                    self.body, _ = open_part("animation", "open_body", pack=pack,
                                             representation=self.settings.representation or None,
                                             width=self.settings.width, height=self.settings.height, fps=30)
                    self.renderer_url = self.body.serve() if self.body.live else ""
                    if self.renderer_url:
                        self.renderer_url += "&" + urlencode({"accent": self.settings.accent, "preview": "1"})
                    self.url = self.body.viewer
                    if self.body.live and hasattr(self.body, "frames"):
                        # A local reader enables the engine's render loop. The
                        # desktop shows its renderer directly: no second RGB
                        # fetch/decoding loop in WebKit's UI process.
                        body = self.body
                        def read_preview():
                            for _ in body.frames():
                                pass
                        self.preview = threading.Thread(target=read_preview, daemon=True, name="avatar-preview")
                        self.preview.start()
                except (ImportError, TypeError) as exc:
                    self.error = f"Install the animation module with avatar/v1 pack support: {exc}"
                except Exception as exc:
                    self.error = str(exc)
            if self.error and self.body:
                self.body.close()
                self.body = None
                self.url = self.renderer_url = ""
            return {"enabled": self.settings.enabled, "url": self.url, "renderer_url": self.renderer_url, "error": self.error,
                    "pack": self.settings.pack, "representation": self.settings.representation,
                    "stream_url": getattr(self.body, "stream_url", "") if self.body else "",
                    "width": self.settings.width, "height": self.settings.height,
                    "catalog": self.catalog(), "status": getattr(self.body, "status", "") if self.body else ""}

    def control(self, op, value=None, ttl_ms=5000):
        with self.lock:
            if self.body:
                self.body.control(op, value, ttl_ms)

    def event(self, event, text):
        if event in {"user", "thinking", "model_step"}:
            self.control("emotion", "thinking")
        elif event == "feeling":
            self.control("emotion", text)
        elif event == "state":
            if text == "speaking":
                self.control("speaking", True, 30000)
            elif text in {"listening", "ready", "stopping", "paused"}:
                self.stop()
            elif text in {"thinking", "listening"}:
                self.control("emotion", text)
        elif event == "done":
            self.control("emotion", "neutral")

    def audio(self, pcm, sample_rate):
        if not self.body:
            return
        try:
            self.clips.put_nowait((self.generation, pcm, sample_rate))
        except queue.Full:
            pass  # presentation drops stale work rather than delaying speech

    def _mouth(self):
        while not self.closed:
            try:
                generation, pcm, rate = self.clips.get(timeout=.1)
            except queue.Empty:
                continue
            if generation != self.generation:
                continue
            import numpy as np
            frames = np.asarray(pcm, dtype=np.float32).reshape(-1)
            step = max(1, int(rate / 30))
            start = time.monotonic()
            for offset in range(0, len(frames), step):
                if self.closed or generation != self.generation:
                    break
                part = frames[offset:offset+step]
                opening = min(1.0, float(np.sqrt(np.mean(part * part))) * 7)
                self.control("speaking", True, 300)
                self.control("jaw", opening, 150)
                time.sleep(max(0, start + (offset + step) / rate - time.monotonic()))
            self.control("jaw", 0, 100)

    def stop(self):
        with self.lock:
            self.generation += 1
            self.control("stop")

    def close(self):
        self.closed = True
        self.stop()
        self.worker.join(timeout=1)
        with self.lock:
            if self.body:
                self.body.close()
                self.body = None
