"""Talking over her: when a voice heard while she speaks is a person taking the floor.

Ported from Jaeger Agent Omni (continuous_voice.py) onto this engine's half
duplex speak watcher. Pure decisions on 16 kHz frames: no device, no model.
The engine hands in a speech probability (its Silero detector) and her own
recent sound; it acts on what :class:`BargeDecider` returns.
"""
from __future__ import annotations

import difflib
import re
from collections import deque

import numpy as np

from ..policy import _BRACKETED_RE, _DANGLING, SAMPLE_RATE

# Every knob of the listening loop, as ui/settings.py DuplexSettings holds it: name -> (default, min, max).
KNOBS = {
    "onset_ms": (60, 20, 400),            # confirmed speech before it counts (and the fast-onset cut)
    "sustained_ms": (260, 80, 1200),      # sustained: the cut; words: when to listen to the words
    "cut_after_ms": (900, 300, 3000),     # dynamic: longer than "yeah"/"uh-huh", shorter than a sentence
    "duck_percent": (25, 0, 100),         # dynamic: her volume while the person is heard
    "end_silence_ms": (650, 200, 2000),   # quiet that ends the person's turn (quasi/full)
    "early_end_ms": (300, 100, 2000),     # same, once the early transcript reads as a finished sentence
    "early_decode_ms": (100, 40, 1000),   # quiet before the speculative transcription starts (quasi/full)
    "min_speech_ms": (220, 60, 1000),     # shorter sounds are not a turn (quasi/full)
    "start_percent": (30, 5, 95),         # speech probability that opens a stretch of speech
    "end_percent": (30, 5, 95),           # ...and below which it counts as quiet
    "loudness_milli": (15, 1, 200),       # RMS x1000 that counts as speech with neural detection off
    "echo_match_percent": (55, 20, 95),   # waveform correlation that counts as her own voice
    "hearing_window_s": (30, 2, 30),
    "wake_after_s": (45, 5, 3600),
}
SWITCHES = ("neural_vad", "echo_guard", "speculative_hearing", "aec", "wake_word", "room_aware")
METHODS = ("onset", "sustained", "words", "dynamic")
BACKCHANNELS = "yeah yes yep yup uh huh mm hmm mhm mmhmm ok okay right sure i see got it oh wow cool nice really"
DEFAULTS = {"method": "words", **{k: v[0] for k, v in KNOBS.items()},
            **{k: k not in ("wake_word",) for k in SWITCHES},
            "wake_words": "", "camera": "asked", "backchannels": BACKCHANNELS}
ECHO_REFERENCE_S = 20             # how much of her own recent sound the echo guard compares with
ECHO_RATE = 8000


def validated(options: dict, current: dict) -> dict:
    """``current`` with ``options`` on it, every value checked; raises ValueError."""
    if not isinstance(options, dict) or set(options) - set(DEFAULTS):
        raise ValueError(f"Unknown duplex options: {sorted(set(options or {}) - set(DEFAULTS))}")
    out = {**current, **options}
    if out["method"] not in METHODS:
        raise ValueError("Unknown interruption method")
    for key in SWITCHES:
        if type(out[key]) is not bool:
            raise ValueError(f"{key} must be true or false")
    for key, (_, low, high) in KNOBS.items():
        if type(out[key]) is not int or not low <= out[key] <= high:
            raise ValueError(f"{key} must be {low}–{high}")
    for key, most in (("backchannels", 400), ("wake_words", 200)):
        if type(out[key]) is not str or len(out[key]) > most:
            raise ValueError(f"{key} must be text, at most {most} characters")
    if out["camera"] not in ("off", "asked", "always"):
        raise ValueError("camera must be off, asked or always")
    return out


def to_reference(pcm, rate: int) -> np.ndarray:
    """Her sound as the echo guard keeps it: mono float32 at 8 kHz."""
    from scipy.signal import resample_poly
    return resample_poly(np.asarray(pcm, dtype=np.float32).reshape(-1), ECHO_RATE, rate).astype(np.float32)


def remember(reference: np.ndarray, pcm, rate: int) -> np.ndarray:
    """``reference`` with ``pcm`` added at the end, keeping the last ECHO_REFERENCE_S."""
    return np.concatenate((reference, to_reference(pcm, rate)))[-ECHO_REFERENCE_S * ECHO_RATE:]


def matches_own_voice(pcm, reference: np.ndarray, threshold: float) -> bool:
    """True when 16 kHz microphone samples are a copy of her recent sound (8 kHz ``reference``).

    Sliding normalized cross-correlation tolerates delay and volume; a
    different utterance with the same pitch does not match it (Omni's
    _matches_own_voice)."""
    from scipy.signal import correlate, resample_poly
    signal = resample_poly(np.asarray(pcm, dtype=np.float32).reshape(-1), 1, 2).astype(np.float64)
    size = min(len(signal), 6000)
    if size < 800:                            # under 100 ms: too little to tell
        return False
    energy_sum = np.r_[0.0, np.cumsum(signal * signal)]
    energy = (energy_sum[size:] - energy_sum[:-size]) / size
    at = int(np.argmax(energy))
    signal = signal[at:at + size]
    signal -= signal.mean()
    power = float(signal @ signal)
    reference = np.asarray(reference, dtype=np.float64)
    if len(reference) < size or power < 1e-8:
        return False
    sums = np.r_[0.0, np.cumsum(reference)]
    squares = np.r_[0.0, np.cumsum(reference * reference)]
    variance = squares[size:] - squares[:-size] - (sums[size:] - sums[:-size]) ** 2 / size
    corr = correlate(reference, signal, mode="valid", method="fft")
    score = np.max(np.abs(corr) / np.sqrt(np.maximum(variance, 1e-12) * power))
    return bool(score >= threshold)


def finished_sentence(text: str) -> bool:
    """Does an early transcript read as a finished sentence, so the turn can end before the full quiet?

    Conservative: it must end in . ? or ! (not "..."), and its last word must
    not leave the clause open ("I want to.", "and the.": Whisper puts a
    full stop on a pause, too)."""
    t = _BRACKETED_RE.sub("", text or "").strip().rstrip(" \"'")
    if not t.endswith((".", "?", "!")) or t.endswith(("...", "\u2026")):
        return False
    words = re.findall(r"[a-z0-9']+", t.lower())
    return bool(words) and words[-1] not in _DANGLING


def _norm(text: str) -> str:
    return " ".join("".join(c for c in text.lower() if c.isalnum() or c.isspace()).split())


def same_words(heard: str, said: str) -> bool:
    """Her own recent words heard back."""
    a, b = _norm(heard), _norm(said)
    return bool(a and b) and (a in b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.65)


def mostly_her_words(heard: str, said: str) -> bool:
    """A stretch of her speech, misheard in places: most heard words are words she just said."""
    words = re.findall(r"[a-z0-9']+", heard.lower())
    hers = set(re.findall(r"[a-z0-9']+", said.lower()))
    return len(words) >= 3 and sum(w in hers for w in words) >= 0.7 * len(words)


class BargeDecider:
    """One reply's watch over the cleaned microphone.

    :meth:`feed` takes each frame and returns what to do now, a list of
    ``"cut"`` (stop her), ``"listen"`` (transcribe :attr:`speech` and hand the
    words to :meth:`judge`), ``"duck"``/``"unduck"`` (lower her voice / bring
    it back). Speech is confirmed by the detector
    (``probability``) over ``onset_ms``/``sustained_ms``, not by loudness alone;
    a stretch whose waveform is her own recent sound (``own_voice``) never
    cuts. Methods, as in Settings: onset and sustained cut on confirmed speech;
    words cuts only on recognized words that are not her own; dynamic lowers
    her voice on sure speech and cuts once they have talked ``cut_after_ms``,
    or said more than a backchannel ("yeah", "uh-huh").
    """

    def __init__(self, options: dict, probability=None, own_voice=None) -> None:
        self.options = options
        self.probability = probability
        self.own_voice = own_voice or (lambda pcm: False)
        self.pre: deque = deque(maxlen=10)
        self.blocked = 0                  # cuts the echo guard refused
        self.backchannels = 0             # "yeah", "uh-huh" heard while ducked: she went on
        self.cut = False
        self._reset()

    def _reset(self) -> None:
        self.active = False
        self.admitted = self.confirmed = self.voiced = self.quiet = self.recheck = 0.0
        self.chunks: list[np.ndarray] = []
        self.asked = False
        self.ducked = False

    @property
    def speech(self) -> np.ndarray:
        """The stretch of speech now heard, from just before it began."""
        return np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)

    @property
    def heard_ms(self) -> float:
        return sum(len(c) for c in self.chunks) * 1000 / SAMPLE_RATE

    def _is_speech(self, frame: np.ndarray) -> bool:
        o = self.options
        if self.probability is None or not o["neural_vad"]:
            return float(np.sqrt(np.mean(frame * frame))) >= o["loudness_milli"] / 1000
        bar = o["end_percent"] if self.active else o["start_percent"]
        return self.probability(frame) >= bar / 100

    def _recent(self, ms: float) -> np.ndarray:
        """The last ``ms`` of confirmed speech (at most 500 ms), no lead-in quiet."""
        want = int(min(ms, 500) * SAMPLE_RATE / 1000)
        tail = self.speech[-want:] if want else np.zeros(0, np.float32)
        return tail

    def _own(self) -> bool:
        return self.options["echo_guard"] and self.own_voice(self._recent(self.confirmed))

    def feed(self, frame) -> list[str]:
        f = np.asarray(frame, dtype=np.float32).reshape(-1)
        ms = len(f) * 1000 / SAMPLE_RATE
        o, actions = self.options, []
        speech = self._is_speech(f)
        if not self.active:
            self.admitted = self.admitted + ms if speech else 0.0
            if self.admitted < o["onset_ms"]:
                self.pre.append(f)
                return actions
            self.active = True
            self.chunks = list(self.pre)
            self.confirmed, self.voiced, self.quiet, self.recheck = self.admitted - ms, 0.0, 0.0, 0.0
        self.pre.append(f)
        self.confirmed = self.confirmed + ms if speech else max(0.0, self.confirmed - ms)
        self.chunks.append(f)
        self.voiced += ms if speech else 0.0
        self.quiet = 0.0 if speech else self.quiet + ms
        if not self.cut:
            method = o["method"]
            if method == "dynamic":
                # Lower her voice on sure speech; stop only if they keep talking (or say a real request: judge).
                if not self.ducked and self.confirmed >= o["sustained_ms"] and not self._own():
                    self.ducked = True
                    actions.append("duck")
                ready = (self.ducked and self.voiced >= o["cut_after_ms"]
                         and self.confirmed >= max(o["onset_ms"], self.recheck))
            elif method == "words":
                ready = False
            else:
                ready = self.confirmed >= max(o["onset_ms"] if method == "onset" else o["sustained_ms"], self.recheck)
            if ready:
                if self._own():
                    self.recheck, self.blocked = self.confirmed + 100, self.blocked + 1
                else:
                    self.cut = True
                    actions.append("cut")
            # Words: listen once the speech is sure and is not her own sound, at its first pause or
            # after cut_after_ms of talking; once per stretch.
            if ((method == "words" or method == "dynamic" and self.ducked) and not self.asked and not self.cut
                    and self.voiced >= o["sustained_ms"]
                    and (self.quiet >= 2 * ms or self.voiced >= o["cut_after_ms"])):
                self.asked = True
                if self._own():
                    self.blocked += 1
                else:
                    actions.append("listen")
        if self.quiet >= o["end_silence_ms"]:
            if self.ducked and not self.cut:
                actions.append("unduck")  # only "uh-huh", or they stopped: her voice comes back
            self._reset()                 # their stretch is over; the next one is judged afresh
        return actions

    def judge(self, heard: str, said: str) -> list[str]:
        """The words of a stretch heard over her (``said`` is what she has said
        this reply). A cut when they are a person's own words."""
        heard = (heard or "").strip()
        if self.cut or not re.search(r"[a-z0-9]", heard.lower()):
            return []
        if self.options["echo_guard"] and (same_words(heard, said) or mostly_her_words(heard, said)):
            self.blocked += 1             # her own words back through the room
            return []
        words = re.findall(r"[a-z']+", heard.lower())
        if (self.options["method"] == "dynamic" and len(words) <= 3
                and set(words) <= set(self.options["backchannels"].lower().split())):
            self.backchannels += 1        # the listener is following, not taking the turn
            return []
        self.cut = True
        return ["cut"]
