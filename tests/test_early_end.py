"""The turn ends early when the early pass already reads as a finished sentence. Model-free."""

from __future__ import annotations

import threading

import numpy as np
import pytest

from jaeger_agent.core.engine import GemmaMultimodal
from jaeger_agent.core.multimodal import duplex
from jaeger_agent.core.policy import (
    EARLY_DECODE_MS, FRAME_MS, MIN_SPEECH_MS, SILENCE_HANGOVER_MS,
)

EARLY = EARLY_DECODE_MS // FRAME_MS
HANG = SILENCE_HANGOVER_MS // FRAME_MS
EARLY_END = duplex.DEFAULTS["early_end_ms"] // FRAME_MS
VOICED = MIN_SPEECH_MS // FRAME_MS + 2


@pytest.mark.parametrize("text, finished", [
    ("What time is it?", True), ("Turn on the lights.", True), ("Yes.", True), ("Stop!", True),
    ('He said "go."', True), ("What is the", False), ("I want to.", False), ("And then the...", False),
    ("Tell me about the.", False), ("Well…", False), ("[BLANK_AUDIO]", False), ("", False),
    ("so we went to the shop and", False),
])
def test_what_reads_as_a_finished_sentence(text, finished) -> None:
    assert duplex.finished_sentence(text) is finished


class _Vad:
    def probability(self, frame) -> float:
        return float(frame[0])


class _Hearing:
    def __init__(self, words: str) -> None:
        self.words = words
        self.calls = 0
        self.done = threading.Event()

    def transcribe(self, audio, abort=None) -> str:
        self.calls += 1
        self.done.set()
        return self.words


class _Runtime:
    def run_turn(self, text: str, *, session_key: str) -> str:
        return "ok"

    def close(self) -> None:
        return None


def _engine(words: str):
    events: list = []
    engine = GemmaMultimodal(play=False, runtime=_Runtime(), audio_mode="plain", on_event=events.append)
    engine._vad, engine.node_stt = _Vad(), _Hearing(words)
    ended: list = []
    engine._on_turn = lambda audio, early=None, *a: ended.append((engine._silent, len(audio), early))
    return engine, ended


def _push(engine, p: float, count: int) -> None:
    for _ in range(count):
        engine._push_frame(np.full(engine.FRAME, p, dtype=np.float32))


def _quiet_until_heard(engine) -> None:
    _push(engine, 1.0, VOICED)
    _push(engine, 0.0, EARLY)
    assert engine.node_stt.done.wait(2)
    engine._early[0].result(2)         # the pass is back before the next quiet frame


def test_a_finished_sentence_ends_the_turn_before_the_full_quiet() -> None:
    assert EARLY < EARLY_END < HANG
    engine, ended = _engine("What time is it?")
    _quiet_until_heard(engine)
    _push(engine, 0.0, EARLY_END - EARLY)
    assert len(ended) == 1, "the turn waited out the whole quiet"
    _, samples, early = ended[0]
    assert samples == (VOICED + EARLY_END) * engine.FRAME
    assert early[0].result() == "What time is it?" and engine.node_stt.calls == 1
    assert engine._duplex_stats["early_ends"] == 1


def test_an_unfinished_sentence_waits_the_full_quiet() -> None:
    engine, ended = _engine("What is the")
    _quiet_until_heard(engine)
    _push(engine, 0.0, HANG - EARLY - 1)
    assert ended == []
    _push(engine, 0.0, 1)
    assert len(ended) == 1 and engine._duplex_stats["early_ends"] == 0


def test_never_before_the_early_end_quiet() -> None:
    engine, ended = _engine("Yes.")
    _quiet_until_heard(engine)
    _push(engine, 0.0, EARLY_END - EARLY - 1)
    assert ended == []


def test_a_pass_still_on_its_way_waits_for_the_full_quiet() -> None:
    gate = threading.Event()
    engine, ended = _engine("Yes.")
    slow = engine.node_stt.transcribe
    engine.node_stt.transcribe = lambda audio, abort=None: (gate.wait(5), slow(audio))[1]
    _push(engine, 1.0, VOICED)
    _push(engine, 0.0, HANG - 1)
    assert ended == []
    _push(engine, 0.0, 1)
    gate.set()
    assert len(ended) == 1 and engine._duplex_stats["early_ends"] == 0


def test_with_early_transcription_off_there_is_no_early_end() -> None:
    engine, ended = _engine("Yes.")
    engine._speculative = False
    _push(engine, 1.0, VOICED)
    _push(engine, 0.0, HANG - 1)
    assert ended == [] and engine.node_stt.calls == 0
    _push(engine, 0.0, 1)
    assert len(ended) == 1
