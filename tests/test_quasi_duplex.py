"""quasi audio: one microphone open, a clear fallback without pyaec. No sound card is opened."""

from __future__ import annotations

import queue
import sys
import threading
from types import SimpleNamespace

from jaeger_agent.core.audio import Silent, Speaker
from jaeger_agent.core.engine import GemmaMultimodal
from jaeger_agent.core.multimodal import lifecycle
from jaeger_agent.ui import operator_runtime
from jaeger_agent.ui.settings import VoiceSettings


class _Runtime:
    def run_turn(self, text: str, *, session_key: str) -> str:
        return "ok"

    def close(self) -> None:
        return None


class _FakeIO:
    """The duplex device's surface, with no stream behind it."""

    def __init__(self, *_devices) -> None:
        self.q: queue.Queue = queue.Queue()
        self.gain = 1.0
        self.echo_cancellation = True
        self.played: list = []
        self.interrupted = 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def play_chunk(self, chunk, rate) -> None:
        self.played.append(len(chunk))

    def is_playing(self) -> bool:
        return False

    def interrupt_playback(self) -> None:
        self.interrupted += 1

    def clear_barge(self) -> None:
        return None


def _engine(events=None, **kw):
    events = [] if events is None else events
    return GemmaMultimodal(runtime=_Runtime(), on_event=events.append, **kw)


def test_quasi_is_offered_in_settings_and_structured_stays_the_default() -> None:
    schema = VoiceSettings.model_json_schema()["properties"]["audio_mode"]
    assert "quasi" in schema["enum"]
    assert VoiceSettings().audio_mode == "structured"


def test_without_pyaec_quasi_says_why_and_falls_back_to_structured(monkeypatch) -> None:
    events: list = []
    engine = _engine(events, audio_mode="quasi", play=True)
    assert engine.outputs == []                 # the duplex device would have been the speaker
    monkeypatch.setattr(lifecycle.dxr, "pyaec", None)
    assert lifecycle.open_duplex_device(engine) is False
    assert engine.audio_mode == "structured" and engine._io is None
    assert [type(out) for out in engine.outputs] == [Speaker]
    said = [e.text for e in events if e.kind == "status"]
    assert any("pyaec" in s and "structured" in s and "multimodal-duplex" in s for s in said)
    assert engine.open_microphone(None) is None   # the app opens its own microphone


def test_without_pyaec_an_app_given_outputs_keeps_them(monkeypatch) -> None:
    speaker = Speaker()
    engine = _engine(audio_mode="quasi", play=True, outputs=[speaker])
    monkeypatch.setattr(lifecycle.dxr, "pyaec", None)
    lifecycle.open_duplex_device(engine)
    assert engine.outputs == [speaker]


def test_the_duplex_device_replaces_the_apps_speaker_so_nothing_is_said_twice(monkeypatch) -> None:
    avatar = SimpleNamespace(play=lambda *a: None, wait=lambda: None, stop=lambda: None)
    engine = _engine(audio_mode="quasi", play=True, outputs=[Speaker(), avatar])
    monkeypatch.setattr(lifecycle.dxr, "pyaec", object())
    monkeypatch.setattr(lifecycle, "AudioIO", _FakeIO)
    assert lifecycle.open_duplex_device(engine) is True
    assert isinstance(engine._io, _FakeIO) and engine.audio_mode == "quasi"
    assert isinstance(engine.outputs[0], Silent) and engine.outputs[1] is avatar


def _operator(engine):
    return SimpleNamespace(engine=engine, microphone=None, audio_thread=None,
                           audio_stop=threading.Event())


def test_the_operator_takes_the_engines_microphone_instead_of_opening_another(monkeypatch) -> None:
    engine = _engine(audio_mode="quasi", play=False)
    engine._io = _FakeIO()
    monkeypatch.setitem(sys.modules, "sounddevice", None)    # opening one would raise ImportError
    operator = _operator(engine)
    operator_runtime._open_microphone(operator, 3)
    assert operator.microphone is not None and operator.audio_thread is None
    assert not engine._mic_muted.is_set()
    operator.microphone.stop()
    operator.microphone.close()
    assert engine._mic_muted.is_set()             # the device stays open to speak; hearing stops
    engine.open_microphone(None)
    assert not engine._mic_muted.is_set()


def test_the_operator_opens_its_own_microphone_when_the_engine_has_none(monkeypatch) -> None:
    opened: dict = {}

    class Stream:
        def __init__(self, **kw) -> None:
            opened.update(kw)

        def start(self) -> None:
            opened["started"] = True

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Stream))
    engine = _engine(audio_mode="plain", play=False)
    operator = _operator(engine)
    operator_runtime._open_microphone(operator, 5)
    try:
        assert opened["device"] == 5 and opened["started"]
        assert isinstance(operator.microphone, Stream)
    finally:
        operator.audio_stop.set()
        operator.audio_thread.join(2)


def test_a_muted_quasi_ear_hears_nothing(monkeypatch) -> None:
    import numpy as np
    engine = _engine(audio_mode="quasi", play=False)
    engine._io = _FakeIO()
    heard: list = []
    monkeypatch.setattr(engine, "_push_frame", lambda frame: heard.append(frame))
    engine._mic_muted.set()
    engine._io.q.put(np.ones((engine.FRAME, 1), np.float32))
    thread = threading.Thread(target=engine._ear_loop_quasi, daemon=True)
    thread.start()
    import time
    deadline = time.time() + 2
    while not engine._io.q.empty() and time.time() < deadline:
        time.sleep(0.01)
    engine._ear_stop.set()
    thread.join(2)
    assert heard == []
