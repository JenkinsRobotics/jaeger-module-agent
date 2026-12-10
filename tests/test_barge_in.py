"""Talking over her (quasi): Silero-confirmed speech, the waveform echo guard and the same-words guard.

Synthetic sound only; no model, no sound card."""

from __future__ import annotations

import queue
import threading
import time

import numpy as np

from jaeger_agent.core.engine import GemmaMultimodal
from jaeger_agent.core.multimodal import duplex

FRAME = 480                                   # 30 ms at 16 kHz


def _voice(seconds: float, rate: int, seed: int) -> np.ndarray:
    """A voice-like sound: a gliding pitch with harmonics, syllable-shaped, and a little breath."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * rate)) / rate
    pitch = 140 + 40 * np.sin(2 * np.pi * rng.uniform(0.5, 2.0) * t + rng.uniform(0, 6))
    phase = 2 * np.pi * np.cumsum(pitch) / rate
    tone = sum(np.sin(k * phase) / k for k in range(1, 6))
    syllables = 0.5 + 0.5 * np.sin(2 * np.pi * rng.uniform(3, 5) * t)
    return (0.2 * tone * syllables + 0.01 * rng.standard_normal(len(t))).astype(np.float32)


def _mic(sound24: np.ndarray, start_s: float, seconds: float, gain: float = 0.3, seed: int = 9) -> np.ndarray:
    """Her sound as the microphone hears it: later, quieter, at 16 kHz, with room noise."""
    from scipy.signal import resample_poly
    piece = sound24[int(start_s * 24000):int((start_s + seconds) * 24000)]
    heard = resample_poly(piece, 2, 3) * gain
    return (heard + 0.003 * np.random.default_rng(seed).standard_normal(len(heard))).astype(np.float32)


# ── the echo guard ──────────────────────────────────────────────────────────

def test_her_own_voice_back_through_the_room_matches_and_another_voice_does_not() -> None:
    hers = _voice(4.0, 24000, seed=1)
    reference = duplex.remember(np.zeros(0, np.float32), hers, 24000)
    assert duplex.matches_own_voice(_mic(hers, 1.3, 0.5), reference, 0.55)
    someone = _voice(0.5, 16000, seed=2)                      # same kind of voice, different words
    assert not duplex.matches_own_voice(someone, reference, 0.55)
    noise = (0.05 * np.random.default_rng(3).standard_normal(8000)).astype(np.float32)
    assert not duplex.matches_own_voice(noise, reference, 0.55)


def test_the_echo_guard_needs_enough_sound_and_a_reference() -> None:
    hers = _voice(2.0, 24000, seed=1)
    reference = duplex.to_reference(hers, 24000)
    assert not duplex.matches_own_voice(_mic(hers, 0.5, 0.05), reference, 0.55)   # 50 ms: too little
    assert not duplex.matches_own_voice(_mic(hers, 0.5, 0.5), np.zeros(0), 0.55)  # she has said nothing


def test_the_reference_keeps_only_her_recent_sound() -> None:
    reference = np.zeros(0, np.float32)
    for seed in range(25):
        reference = duplex.remember(reference, _voice(1.0, 24000, seed), 24000)
    assert len(reference) == duplex.ECHO_REFERENCE_S * duplex.ECHO_RATE


def test_her_words_heard_back_are_hers() -> None:
    said = "The weather today is sunny with a light breeze from the west."
    assert duplex.same_words("weather today is sunny", said)
    assert duplex.mostly_her_words("the whether today is sunny with", said)
    assert not duplex.same_words("what time is it", said)
    assert not duplex.mostly_her_words("stop what time is it", said)


# ── the barge decision ──────────────────────────────────────────────────────

class _Detector:
    """The test writes the speech probability into each frame's first sample."""

    def probability(self, frame) -> float:
        return float(frame[0])


def _frames(p: float, count: int, level: float = 0.1) -> list[np.ndarray]:
    out = []
    for _ in range(count):
        f = np.full(FRAME, level, np.float32)
        f[0] = p
        out.append(f)
    return out


def _run(decider, frames) -> list[str]:
    actions: list[str] = []
    for f in frames:
        actions += decider.feed(f)
    return actions


def _options(**changes) -> dict:
    return {**duplex.DEFAULTS, **changes}


def test_loud_sound_that_is_not_speech_never_cuts() -> None:
    decider = duplex.BargeDecider(_options(method="sustained"), _Detector().probability)
    assert _run(decider, _frames(0.0, 60, level=0.5)) == []      # a door, music: loud, but not a voice


def test_sustained_speech_cuts_once_and_a_short_sound_does_not() -> None:
    decider = duplex.BargeDecider(_options(method="sustained"), _Detector().probability)
    assert _run(decider, _frames(1.0, 4) + _frames(0.0, 30)) == []    # a cough
    actions = _run(decider, _frames(1.0, 12))
    assert actions == ["cut"]
    assert _run(decider, _frames(1.0, 20)) == []                       # once


def test_fast_onset_cuts_on_the_first_confirmed_speech() -> None:
    decider = duplex.BargeDecider(_options(method="onset", onset_ms=60), _Detector().probability)
    assert _run(decider, _frames(1.0, 1)) == []
    assert _run(decider, _frames(1.0, 1)) == ["cut"]                  # 60 ms of speech


def test_with_neural_detection_off_loudness_decides() -> None:
    decider = duplex.BargeDecider(_options(method="sustained", neural_vad=False), _Detector().probability)
    assert _run(decider, _frames(0.0, 15, level=0.1)) == ["cut"]
    quiet = duplex.BargeDecider(_options(method="sustained", neural_vad=False), _Detector().probability)
    assert _run(quiet, _frames(0.0, 15, level=0.005)) == []


def test_her_own_voice_coming_back_never_cuts() -> None:
    decider = duplex.BargeDecider(_options(method="sustained"), _Detector().probability,
                                  own_voice=lambda pcm: True)
    assert _run(decider, _frames(1.0, 40)) == []
    assert decider.blocked >= 1
    guard_off = duplex.BargeDecider(_options(method="sustained", echo_guard=False), _Detector().probability,
                                    own_voice=lambda pcm: True)
    assert _run(guard_off, _frames(1.0, 12)) == ["cut"]


def test_the_words_method_listens_and_cuts_only_on_a_persons_words() -> None:
    said = "Here is a long story about the sea and the ships that sail on it."
    decider = duplex.BargeDecider(_options(method="words"), _Detector().probability)
    actions = _run(decider, _frames(1.0, 12) + _frames(0.0, 3))
    assert actions == ["listen"] and len(decider.speech) >= 12 * FRAME
    assert decider.judge("the ships that sail on it", said) == []      # her own words through the room
    assert decider.judge("", said) == []
    assert decider.judge("wait, what time is it?", said) == ["cut"]
    assert decider.judge("and another thing", said) == []              # already cut


def test_the_words_method_does_not_listen_to_her_own_waveform() -> None:
    decider = duplex.BargeDecider(_options(method="words"), _Detector().probability, own_voice=lambda pcm: True)
    assert _run(decider, _frames(1.0, 12) + _frames(0.0, 3)) == []
    assert decider.blocked == 1


# ── in the speak watcher ────────────────────────────────────────────────────

class _Runtime:
    def run_turn(self, text: str, *, session_key: str) -> str:
        return "ok"

    def close(self) -> None:
        return None


class _Voice:
    sample_rate = 24000

    def __init__(self, seconds: float = 2.0) -> None:
        self.sound = _voice(seconds, 24000, seed=1)

    def synth(self, text: str):
        yield self.sound

    def set_voice(self, voice: str) -> None:
        return None


class _Hearing:
    def __init__(self, words: str) -> None:
        self.words = words

    def transcribe(self, audio, abort=None) -> str:
        return self.words


class _IO:
    """The duplex device: it plays for ``seconds`` unless interrupted; the test feeds its microphone."""

    def __init__(self, seconds: float = 3.0) -> None:
        self.q: queue.Queue = queue.Queue()
        self.gain = 1.0
        self.echo_cancellation = True
        self.interrupted = threading.Event()
        self.gains: list[float] = []
        self._until = time.monotonic() + seconds

    def play_chunk(self, chunk, rate) -> None:
        return None

    def is_playing(self) -> bool:
        self.gains.append(self.gain)
        return not self.interrupted.is_set() and time.monotonic() < self._until

    def interrupt_playback(self) -> None:
        self.interrupted.set()

    def clear_barge(self) -> None:
        return None


def _speaking_engine(method: str, words: str = "", **options):
    events: list = []
    engine = GemmaMultimodal(play=True, runtime=_Runtime(), audio_mode="quasi", on_event=events.append)
    engine._io, engine._barge_vad = _IO(), _Detector()
    engine.node_tts, engine.node_stt = _Voice(), _Hearing(words)
    engine._duplex = {**engine._duplex, "method": method, **options}
    return engine, events


def _talk_over(engine, frames, delay: float = 0.2) -> threading.Thread:
    def feed():
        time.sleep(delay)
        for f in frames:
            engine._io.q.put(f.reshape(-1, 1))
            time.sleep(0.002)
    thread = threading.Thread(target=feed, daemon=True)
    thread.start()
    return thread


def test_a_person_talking_over_her_stops_her_and_is_heard_next() -> None:
    engine, events = _speaking_engine("sustained")
    feeder = _talk_over(engine, _frames(1.0, 20))
    started = time.monotonic()
    engine._speak("A long reply.")
    feeder.join(2)
    assert engine._io.interrupted.is_set() and time.monotonic() - started < 2.5
    assert engine._duplex_stats["interruptions"] == 1
    assert len(engine._barge_tail) >= 12            # what they said, kept for the ear
    assert not engine.speaking.is_set()


def test_noise_while_she_speaks_lets_her_finish() -> None:
    engine, _ = _speaking_engine("sustained")
    engine._io = _IO(seconds=0.6)
    feeder = _talk_over(engine, _frames(0.0, 20, level=0.5), delay=0.05)
    engine._speak("A short reply.")
    feeder.join(2)
    assert not engine._io.interrupted.is_set() and engine._barge_tail == []


def test_the_words_method_stops_for_words_but_not_for_her_own_words() -> None:
    engine, _ = _speaking_engine("words", words="A long reply.")       # her own words back
    engine._io = _IO(seconds=1.0)
    _talk_over(engine, _frames(1.0, 12) + _frames(0.0, 3)).join(0)
    engine._speak("A long reply.")
    assert not engine._io.interrupted.is_set()
    engine, _ = _speaking_engine("words", words="Hold on, what about tomorrow?")
    _talk_over(engine, _frames(1.0, 12) + _frames(0.0, 3))
    engine._speak("A long reply.")
    assert engine._io.interrupted.is_set()


def test_continue_mode_never_cuts() -> None:
    from jaeger_agent.core.multimodal.nodes import dxr
    engine, _ = _speaking_engine("onset")
    engine._io = _IO(seconds=0.6)
    before = dxr.BARGE_MODE
    dxr.BARGE_MODE = "continue"
    try:
        _talk_over(engine, _frames(1.0, 15), delay=0.05)
        engine._speak("A reply.")
    finally:
        dxr.BARGE_MODE = before
    assert not engine._io.interrupted.is_set()


# ── dynamic: duck first, stop if they keep talking ──────────────────────────

def test_dynamic_lowers_her_voice_then_stops_only_if_they_keep_talking() -> None:
    decider = duplex.BargeDecider(_options(method="dynamic", sustained_ms=260, cut_after_ms=900),
                                  _Detector().probability)
    assert _run(decider, _frames(1.0, 4)) == []                       # not sure yet
    assert _run(decider, _frames(1.0, 8)) == ["duck"]                 # sure: lower, do not stop
    assert "cut" not in _run(decider, _frames(1.0, 10))               # ~660 ms: still under cut_after
    assert _run(decider, _frames(1.0, 12)) == ["cut"]                 # past 900 ms of speech


def test_dynamic_brings_her_voice_back_when_they_stop() -> None:
    decider = duplex.BargeDecider(_options(method="dynamic", end_silence_ms=650), _Detector().probability)
    actions = _run(decider, _frames(1.0, 12) + _frames(0.0, 25))
    assert actions == ["duck", "listen", "unduck"]
    assert not decider.cut


def test_dynamic_goes_on_over_uh_huh_and_stops_for_a_request() -> None:
    said = "So the train leaves at nine and arrives at noon."
    decider = duplex.BargeDecider(_options(method="dynamic"), _Detector().probability)
    _run(decider, _frames(1.0, 12) + _frames(0.0, 3))
    assert decider.judge("Uh-huh.", said) == [] and decider.backchannels == 1
    assert decider.judge("mm hmm yeah", said) == []
    assert decider.judge("Wait, which platform?", said) == ["cut"]


def test_dynamic_does_not_duck_for_her_own_echo() -> None:
    decider = duplex.BargeDecider(_options(method="dynamic"), _Detector().probability, own_voice=lambda pcm: True)
    assert _run(decider, _frames(1.0, 50)) == []


def test_dynamic_ducks_the_device_and_restores_it_after_a_backchannel() -> None:
    engine, _ = _speaking_engine("dynamic", words="yeah")
    engine._io = _IO(seconds=2.0)
    _talk_over(engine, _frames(1.0, 12) + _frames(0.0, 25), delay=0.05)
    engine._speak("A long reply.")
    io = engine._io
    assert not io.interrupted.is_set()
    assert 0.25 in io.gains and io.gains[-1] == 1.0 and io.gain == 1.0
    assert engine._duplex_stats["ducks"] == 1 and engine._duplex_stats["backchannels"] == 1


def test_dynamic_stops_her_when_they_keep_talking() -> None:
    engine, _ = _speaking_engine("dynamic", words="")
    _talk_over(engine, _frames(1.0, 40), delay=0.05)
    engine._speak("A long reply.")
    assert engine._io.interrupted.is_set() and engine._io.gain == 1.0
