"""Bounded microphone dictation. It returns text without running an agent turn."""
import re
import threading

RATE = 16000
NOT_WORDS = re.compile(r"\[[^\]]*\]|\([^)]*\)")
LONGEST_S = 120


class Dictation:
    def __init__(self):
        self.lock = threading.RLock()
        self.stream = None
        self.frames = []
        self.stt = None
        self.processing = False

    @property
    def busy(self):
        return self.stream is not None or self.processing

    def start(self, device=None):
        import sounddevice
        with self.lock:
            if self.busy:
                raise ValueError("Already recording or transcribing")
            frames = self.frames = []
            count = 0
            def capture(audio, *_):
                nonlocal count
                remaining = RATE * LONGEST_S - count
                if remaining > 0:
                    part = audio[:remaining, 0].copy()
                    frames.append(part)
                    count += len(part)
            stream = sounddevice.InputStream(samplerate=RATE, channels=1, device=device, callback=capture)
            try:
                stream.start()
            except Exception:
                stream.close()
                self.frames = []
                raise
            self.stream = stream

    def cancel(self):
        """Release the input device when the composer or application closes."""
        with self.lock:
            stream, self.stream = self.stream, None
            if stream:
                try:
                    stream.stop()
                finally:
                    stream.close()
            self.frames = []

    def stop(self, reader=None, model=None) -> str:
        with self.lock:
            if self.stream is None:
                raise ValueError("Not recording")
            self.processing = True
            frames = self.frames
            try:
                self.cancel()
                if not frames:
                    return ""
                import numpy
                words = str((reader or self._own(model)).transcribe(numpy.concatenate(frames)))
                return " ".join(NOT_WORDS.sub(" ", words).split())
            finally:
                self.processing = False

    def _own(self, model):
        if self.stt is None:
            from ..core.engine import stt_mod
            reader = stt_mod.build()
            reader.load(lambda *_: None, **({"model_name": model} if model else {}))
            self.stt = reader
        return self.stt
