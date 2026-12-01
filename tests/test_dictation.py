import sys
import types

import numpy
import pytest

from jaeger_agent.ui.dictation import Dictation


class Stream:
    def __init__(self, callback, **_): self.callback = callback
    def start(self): self.callback(numpy.ones((160, 1), dtype=numpy.float32))
    def stop(self): pass
    def close(self): pass


class Reader:
    def transcribe(self, audio): return f" [BLANK_AUDIO] {len(audio)} samples (music) "


def test_dictation_records_between_start_and_stop_and_returns_the_words(monkeypatch):
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Stream))
    dictation = Dictation()
    with pytest.raises(ValueError):
        dictation.stop(Reader())
    dictation.start()
    with pytest.raises(ValueError):
        dictation.start()
    assert dictation.stop(Reader()) == "160 samples"
    with pytest.raises(ValueError):
        dictation.stop(Reader())
