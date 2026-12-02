import sys
import types

import numpy
import pytest

from jaeger_agent.ui.dictation import Dictation


class Stream:
    def __init__(self, callback, **_):
        self.callback = callback

    def start(self):
        self.callback(numpy.ones((160, 1), dtype=numpy.float32))

    def stop(self):
        pass

    def close(self):
        pass


class Reader:
    def transcribe(self, audio):
        return f" [BLANK_AUDIO] {len(audio)} samples (music) "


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


def test_failed_start_releases_microphone_and_can_retry(monkeypatch):
    closed = []

    class Broken(Stream):
        def start(self):
            raise RuntimeError("device busy")

        def close(self):
            closed.append(True)

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Broken))
    d = Dictation()
    with pytest.raises(RuntimeError):
        d.start()
    assert closed and not d.busy
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Stream))
    d.start()
    d.cancel()
    assert not d.busy and not d.frames
    d.start()
    assert d.stop(Reader()) == "160 samples"
