"""Dictation: record from the microphone between a start and a stop, and give the words back as text. No agent turn is run."""
import re
import threading

RATE = 16000
NOT_WORDS = re.compile(r"\[[^\]]*\]|\([^)]*\)")
LONGEST_S = 120            # what one dictation keeps; speech after that is dropped


class Dictation:
    def __init__(self):
        self.lock = threading.Lock()
        self.stream = None
        self.frames = []
        self.stt = None        # this module's own reader, loaded the first time no voice engine has one to lend

    def start(self, device=None):
        import sounddevice
        with self.lock:
            if self.stream:
                raise ValueError("Already recording")
            frames = self.frames = []
            def capture(audio, *_):
                if len(frames) * len(audio) < RATE * LONGEST_S:
                    frames.append(audio[:, 0].copy())
            self.stream = sounddevice.InputStream(samplerate=RATE, channels=1, device=device, callback=capture)
            self.stream.start()

    def stop(self, reader=None, model=None) -> str:
        """Stop recording and return what was said. `reader` is a loaded speech-to-text node to use, when there is one."""
        with self.lock:
            stream, self.stream, frames = self.stream, None, self.frames
        if not stream:
            raise ValueError("Not recording")
        stream.stop()
        stream.close()
        if not frames:
            return ""
        import numpy
        words = str((reader or self._own(model)).transcribe(numpy.concatenate(frames)))
        return " ".join(NOT_WORDS.sub(" ", words).split())      # Whisper writes silence and noise as [BLANK_AUDIO], (music)

    def _own(self, model):
        if self.stt is None:
            from ..core.engine import stt_mod
            self.stt = stt_mod.build()
            self.stt.load(lambda *_: None, **({"model_name": model} if model else {}))
        return self.stt
