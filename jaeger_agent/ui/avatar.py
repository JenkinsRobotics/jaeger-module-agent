"""Presentation adapter for jaeger-animation's public avatar body API.

Packs/renderers stay in their owning modules. Selecting a look changes no
agent identity, memory, permissions, or model. Audio is played by the existing
speech engine; this adapter follows its PCM envelope without replaying it.
"""
from pathlib import Path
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
        self.latest_frame = None
        self.latest_at = 0.0                # when it was drawn, on the audio clock (core/timeline.py)
        self.thumbnail_at = 0.0
        self.thumbnail_png = None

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
            self.latest_frame = self.thumbnail_png = None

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
                                             width=self.settings.width, height=self.settings.height, fps=self.settings.fps, gpu=self.settings.gpu)
                    from ..body.tools import avatar_tool
                    self.body.on_cue = lambda call, body=self.body: avatar_tool(body.control)(**{k: v for k, v in call.items() if k != 'hold'})
                    self.renderer_url = self.body.serve() if self.body.live else ""
                    if self.renderer_url:
                        self.renderer_url += "&" + urlencode({"accent": self.settings.accent, "preview": "1", "bar": "0"})   # the app draws the framing buttons
                    self.url = self.body.viewer
                    if hasattr(self.body, "frames"):
                        # A local reader enables the engine's render loop. The
                        # desktop shows its renderer directly: no second RGB
                        # fetch/decoding loop in WebKit's UI process.
                        body = self.body
                        def read_preview():
                            for frame in body.frames():
                                # Atomic reference swap; do not block renderer shutdown
                                # on the configuration lock held by configure().
                                if self.body is body:
                                    from ..core.timeline import now_ms
                                    self.latest_at = now_ms()
                                    self.latest_frame = frame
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

    def tools(self):
        """What the avatar view's buttons can do with this look: its framing now, and what it can be told."""
        with self.lock:
            body = self.body
        if not body:
            return {"view": None, "offers": {}}
        view = getattr(body, "view", None)
        return {"view": {**view, "can": getattr(body, "view_can", {})} if view else None, "offers": body.offers}

    def frame(self, values):
        """Set the framing (turn, full, zoom): how she is seen, not what she does."""
        with self.lock:
            if not self.body or not hasattr(self.body, "frame"):
                raise ValueError("This avatar has no framing")
            return self.body.frame(turn=values.get("turn"), full=values.get("full"), zoom=values.get("zoom"))

    def control(self, op, value=None, ttl_ms=5000):
        with self.lock:
            if self.body:
                return self.body.control(op, value, ttl_ms)
            return {"ok": False, "error": "No avatar attached"}

    def thumbnail(self):
        """Small current frame for desktop identity, or None before rendering.

        Uses the same video channel for vector, sprite, bitmap and video packs.
        No new body, permission or inference runtime is created by an icon.
        """
        with self.lock:
            frame = self.latest_frame
            if not frame:
                return None
            width, height, _, rgb = frame
            # The public stream sends a 0x0 heartbeat before its first picture.
            if width <= 0 or height <= 0 or len(rgb) != width * height * 3:
                return None
            if self.thumbnail_png and time.monotonic() - self.thumbnail_at < 1:
                return self.thumbnail_png
            from io import BytesIO
            from PIL import Image
            picture = Image.frombytes("RGB", (width, height), bytes(rgb))
            picture.thumbnail((128, 128), Image.Resampling.LANCZOS)
            output = BytesIO()
            picture.save(output, "PNG")
            self.thumbnail_png, self.thumbnail_at = output.getvalue(), time.monotonic()
            return self.thumbnail_png

    def event(self, event, text):
        if event in {"user", "thinking", "model_step"}:
            self.control("emotion", "thinking")
        elif event == "feeling":
            self.control("emotion", text)
        elif event == "state":
            if text in {"listening", "ready", "stopping", "paused"}:
                self.stop()
            elif text == "thinking":
                self.control("emotion", text)
            elif text == "hearing you":             # the person began to speak: she attends, if this look has the face
                self.control("emotion", "listening")
        elif event == "done":
            self.control("emotion", "neutral")

    def play(self, pcm, sample_rate):
        """Engine output AFTER Speaker: its play() has accepted this chunk.

        Synthesis events can arrive a full sentence before playback. Anchor
        presentation to the output clock so queued clips cannot accumulate drift.
        """
        started_at_s = time.monotonic()
        with self.lock:
            if self.body:
                self.body.player.play(pcm, sample_rate, getattr(pcm, 'marks', ()), getattr(pcm, 'cues', ()), started_at_s=started_at_s)

    def wait(self):
        with self.lock:
            body = self.body
        if body:
            body.player.wait()

    def stop(self):
        with self.lock:
            if self.body:
                self.body.player.stop()
            self.control("stop")

    def close(self):
        self.stop()
        with self.lock:
            if self.body:
                self.body.close()
                self.body = None
            self.latest_frame = self.thumbnail_png = None
