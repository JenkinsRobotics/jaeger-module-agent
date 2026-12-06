"""Where the agent's voice goes.  The app decides; the engine only fans out.

An output is anything with ``play(chunk, rate)``, ``wait()`` and ``stop()``:
a speaker, a robot's sound card, an avatar's lip sync.  ``play`` gets mono
float32 at ``rate`` Hz and may block until the output is ready for the next
chunk, which keeps later outputs in the list in step with the first.
``wait`` returns once everything given has been heard; ``stop`` cuts it off.

``rate`` is the voice's own, whatever it is: each output brings it to its own
device (docs/realtime_contract.md, "Sample rates").

Sound comes in the same way round: the app feeds ``engine.push_audio``.
"""
from __future__ import annotations

import threading
import time


class Speaker:
    """A sound card on this machine; ``device=None`` is the system default."""

    def __init__(self, device: int | str | None = None) -> None:
        self.device = device
        self._busy = False
        self._stops = 0

    def play(self, chunk, rate: int) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError(
                "sounddevice is required for playback; install jaeger-agent"
            ) from exc
        if self._busy:
            stops = self._stops
            sd.wait()                  # chunk N finishes while N+1 was made
            if self._stops != stops:   # it was cut while N played: N+1 is not started
                return
        sd.play(chunk, rate, device=self.device)
        self._busy = True

    def wait(self) -> None:
        if self._busy:
            import sounddevice as sd

            sd.wait()
            self._busy = False

    def stop(self) -> None:
        self._stops += 1
        if self._busy:
            import sounddevice as sd

            sd.stop()
            self._busy = False


class Silent:
    """Nowhere. It keeps a speaker's time without making a sound, so turn taking, the avatar and the realtime
    events run as they would aloud: for a client that plays the audio tap itself, a headless run, or a test
    (``realtime=False`` takes no time at all)."""

    def __init__(self, realtime: bool = True) -> None:
        self.realtime = realtime
        self._until = 0.0
        self._stopped = threading.Event()

    def _sleep(self) -> None:
        if self.realtime:
            self._stopped.wait(max(0.0, self._until - time.monotonic()))
        self._stopped.clear()

    def play(self, chunk, rate: int) -> None:
        self._sleep()                  # chunk N finishes, as on a speaker
        self._until = time.monotonic() + len(chunk) / rate

    def wait(self) -> None:
        self._sleep()

    def stop(self) -> None:
        self._until = 0.0
        self._stopped.set()


__all__ = ["Silent", "Speaker"]
