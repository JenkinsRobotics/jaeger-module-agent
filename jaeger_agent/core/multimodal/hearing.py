"""Microphone framing, transcription workers and echo rejection.

Receives the existing engine explicitly; the facade owns resources and locks.
"""
from __future__ import annotations
import difflib
import queue
import threading
import time
import numpy as np
from ..context import (
    is_own_voice_echo,
    is_stock_hallucination,
)
from ..policy import (
    FRAME_MS,
    SILERO_CLOSE_P,
    SILERO_OPEN_P,
    closes_conversation,
)
from . import duplex
from .nodes import _agc_gain, sentence_turn

def _preview_loop(self) -> None:
    """Decode the FORMING turn every second, like the CLI's LIVE panel.

    Silence between "you started talking" and "here is what you said" is
    where a voice app feels deaf — the console UI solved it by re-decoding
    the accumulating audio once a second and showing the churn. Same model
    as the final pass, behind one lock, and nothing shown here is ever
    committed: the endpoint flush is still the only writer of record.
    """
    while not self._preview_stop.wait(1.0):
        try:
            self._preview_pass()
        except Exception:
            pass                  # a failed preview must never disturb it


def _preview_pass(self) -> None:
    if not self._in_speech or self.speaking.is_set() or self.stt is None:
        return
    frames = list(self._frames)                    # snapshot, no lock
    if len(frames) - self._preview_decoded < 16:   # <0.5s of new audio
        return
    self._preview_decoded = len(frames)
    audio = np.concatenate(frames[-500:])          # cap the window at 15s
    # Gives way the moment the person goes quiet: the early pass is next.
    text = self.node_stt.transcribe(
        audio, abort=lambda: self._early is not None or not self._in_speech)
    if text and self._in_speech:
        self._emit("live", text + " \u258c")


class _DuplexMicrophone:
    """The app's handle on a microphone the engine's duplex device already
    has open: stopping it stops the hearing, not the device (it also speaks)."""

    def __init__(self, engine) -> None:
        self._engine = engine

    def stop(self) -> None:
        self._engine._mic_muted.set()

    def close(self) -> None:
        self._engine._mic_muted.set()


def open_microphone(self, device=None):
    """The microphone, when the engine owns it (quasi/full: the echo
    canceller must see the mic and the speaker on one clock). ``None``
    otherwise: the app opens its own and feeds :meth:`push_audio`."""
    if self._io is None:
        return None
    self._mic_muted.clear()
    return _DuplexMicrophone(self)


def push_audio(self, frame: np.ndarray) -> None:
    """One frame in. Endpointing, then the five stages on a full turn."""
    if self._closing or self._paused.is_set():
        return
    if self.half_duplex and self.speaking.is_set():
        return                    # half duplex: the mic is closed
    # Accept ANY block size and re-chunk internally. Requiring exactly one
    # frame length made this a silent no-op for every caller whose audio
    # device disagreed — sounddevice hands out whatever blocksize it was
    # opened with, and a mismatch dropped every frame without a word. An
    # engine that ignores its only input must say so or handle it; this
    # handles it.
    if self.audio_mode in ("quasi", "full"):
        return                    # duplex audio pipeline own their AEC device
    self._tick_hold()
    block = np.asarray(frame, dtype=np.float32).reshape(-1)
    if block.size == 0:
        return
    rms = float(np.sqrt(np.mean(block ** 2)))
    self._agc["peak"] = max(rms, self._agc["peak"] * 0.998)
    self._agc["noise"] = min(max(rms, 1e-4),
                             self._agc["noise"] * 1.0005)
    block = block * _agc_gain(self._agc["peak"], self._agc["noise"])
    self._residue = np.concatenate([self._residue, block])
    while self._residue.size >= self.FRAME:
        piece, self._residue = (self._residue[:self.FRAME],
                                self._residue[self.FRAME:])
        self._push_frame(piece)


def _push_frame(self, frame: np.ndarray) -> None:
    p = self._vad.probability(frame)
    bar = SILERO_CLOSE_P if self._in_speech else SILERO_OPEN_P
    if p >= bar:
        if not self._in_speech:
            self._in_speech = True
            self._voiced = self._silent = 0
            self._frames = list(self._pre)     # the start of the first word (PRE_ROLL_MS)
            self._pre.clear()
            self._started = time.time()
            self._emit("state", "hearing you")
            self._emit("latency", "Speech detected", 0.0)
        self._frames.append(frame)
        self._voiced += 1
        self._silent = 0
        if self._voiced == self._minb:     # long enough to be speech, not a click
            self._picked_up()
        if self._early is not None:        # they kept talking: not the end
            self._early[0].cancel()
            self._early[1].set()
            self._early = None
        return
    if not self._in_speech:
        self._pre.append(frame)
        return
    self._frames.append(frame)
    self._silent += 1
    if self._silent == self._early_at and self._voiced >= self._minb and self._speculative:
        unwanted = threading.Event()
        carried, said = list(self._carry), self._speech_n
        # Nobody needs it if they keep talking, in this phrase or a new one.
        self._early = (self._decoder.submit(
            self.node_stt.transcribe, np.concatenate([*carried, *self._frames]),
            abort=lambda: unwanted.is_set() or self._speech_n != said),
            unwanted, len(carried))
    if (self._early is not None and self._early_end_at <= self._silent < self._hang
            and self._voiced >= self._minb and _reads_finished(self._early[0])):
        # The early pass already heard these words, and they read as a finished sentence:
        # no need to wait out the rest of the quiet (Omni's early end of turn).
        self._duplex_stats["early_ends"] += 1
        return self._finish_phrase()
    if self._silent >= self._hang:
        if self._voiced >= self._minb:
            self._finish_phrase()
        else:
            # Too short to be a phrase (a click, or the detector's memory
            # of a voice from before the mic was shut). Left open it would
            # take in all the quiet up to the next thing said, and hearing
            # makes words up out of a long quiet ("Thank you.").
            self._drop_phrase()


def _reads_finished(future) -> bool:
    """The early pass is back, without failing, and reads as a finished sentence."""
    if not future.done() or future.cancelled() or future.exception() is not None:
        return False
    return duplex.finished_sentence(future.result() or "")


def _drop_phrase(self) -> None:
    if self._in_speech:
        self.timeline.user_end(False, self._silent * FRAME_MS)
    if self._early is not None:
        self._early[0].cancel()
        self._early[1].set()
        self._early = None
    self._in_speech = False
    self._frames = []
    self._voiced = self._silent = 0
    self._preview_decoded = 0


def _picked_up(self) -> None:
    """Someone is speaking again. If what they said before is still on its
    way to an answer, and she has made no sound of it, they were pausing,
    not finished: a phrase ends on half a second of quiet, and a person
    thinking of their next words is quiet for longer. The turn that is
    answering it sees this (:meth:`_gone`), drops the answer, and what they
    say now joins what they said. Once she has made a sound it is a cut-in
    instead, and stays one."""
    self._speech_n += 1
    if self._answering and not self._sounded:
        self._joining = True
        self.force_listen()           # stop writing an answer nobody will hear


def _gone(self) -> bool:
    """They have gone on talking since the phrase now being answered
    ended, and she has made no sound of the answer."""
    return (self._mark is not None and self._speech_n != self._mark
            and not self._sounded)


def _finish_phrase(self) -> None:
    """The phrase is over: on to the five stages. A closed mic answers it
    here, before it takes another frame. An open one (or a closed one that
    listens while she thinks) gives the turn a thread of its own and goes
    on hearing, so a person can go on, or cut in."""
    audio = np.concatenate(self._frames)
    self.timeline.user_end(True, self._silent * FRAME_MS)
    self._in_speech = False
    self._frames = []
    self._voiced = self._silent = 0
    early, self._early = self._early, None
    early = (early[0], early[2]) if early else None   # the early pass, and how much carried sound it heard
    if not self._apart:
        return self._on_turn(audio, early)
    before, judged = self._judged, threading.Event()
    self._judged = judged
    threading.Thread(target=self._heard,
                     args=(audio, early, self._speech_n, before, judged),
                     daemon=True, name="heard-turn").start()


def _heard(self, audio: np.ndarray, early, mark: int,
           before: threading.Event, judged: threading.Event) -> None:
    try:
        before.wait(30)               # made out in the order they were said
        self._on_turn(audio, early, mark, judged)
    except Exception as exc:          # nobody is waiting on this thread
        if not getattr(exc, "told", False):
            self._emit("status", f"error: {exc}")
    finally:
        judged.set()


def end_phrase(self) -> None:
    """Whoever feeds :meth:`push_audio` says the sound has stopped: a mic
    that was closed, or gated while the agent talks. A phrase that is
    forming ends here, instead of waiting for a quiet that will not come.
    Call it from the thread that pushes the sound."""
    if not self._in_speech:
        return
    if self._voiced >= self._minb:
        return self._finish_phrase()
    self._drop_phrase()               # too short to be a phrase


def _ear_loop_quasi(self) -> None:
    while not self._ear_stop.is_set():
        self._tick_hold()
        if self._barge_tail and not self.speaking.is_set():
            # What they said over her, now she has stopped for it: heard first, as one phrase with what follows.
            tail, self._barge_tail = self._barge_tail, []
            for f1 in tail:
                _ear_frame(self, f1)
            continue
        try:
            fr = self._io.q.get(timeout=0.2)
        except queue.Empty:
            continue
        if self._paused.is_set() or self._mic_muted.is_set():
            continue
        if self.speaking.is_set():
            continue                    # the speak watcher owns these
        _ear_frame(self, fr.reshape(-1))


def _ear_frame(self, f1: np.ndarray) -> None:
    self._emit("mic", data=f1)
    self._residue = np.concatenate([self._residue, f1])
    while self._residue.size >= self.FRAME:
        piece, self._residue = (self._residue[:self.FRAME],
                                self._residue[self.FRAME:])
        self._push_frame(piece)


def _ear_loop_full(self) -> None:
    eng, gov, anchor = self._seng, self._sgov, self._sanchor
    st = {"agg_at": 0.0, "considered": True}
    while not self._ear_stop.is_set():
        try:
            fr = self._io.q.get(timeout=0.2)
            if self._mic_muted.is_set():
                continue
            f1 = fr.reshape(-1)
            self._emit("mic", data=f1)
            eng.feed(f1)
            gov.observe(f1)
        except queue.Empty:
            pass
        if self._paused.is_set():
            continue
        if self.speaking.is_set():
            continue
        now = time.monotonic()
        try:
            buf_s = float(eng.buffer_seconds)
        except TypeError:
            buf_s = float(eng.buffer_seconds())
        act = gov.action(now, eng.undecoded_seconds,
                         bool(eng.display_text()), buffer_s=buf_s)
        drift = False
        if act == "wait" and anchor.should_flush(eng, now):
            act, drift = "flush", True
        commits: list = []
        if act == "flush":
            commits = eng.flush()
            eng.reset_audio()
            anchor.reset()
        elif act != "wait":
            commits = eng.decode_pass()
        if act != "wait":
            gov.note_commits(len(commits), now)
            if not commits:
                self._label_q.clear()
        quiet = (act == "wait" and self._agg.turns()
                 and not st["considered"]
                 and now - st["agg_at"] >= 1.5)
        if commits:
            st["agg_at"], st["considered"] = now, False
        for s_ in commits:
            label = (self._label_q.pop(0) if self._label_q
                     else (self._sann.last or {}))
            if (label.get("energy_db", 0.0) < -30.0
                    and is_stock_hallucination(s_, 0)):
                continue
            fp = label.get("_fp")
            if fp is not None and is_own_voice_echo(
                    [float(x) for x in fp], time.time()):
                continue
            self._agg.push(sentence_turn(s_, label))
            self._emit("live", self._agg.text())
        boundary = None
        wake = self._agg.wake() if commits else None
        if wake is not None:
            boundary = "addressed command"
        elif ((act == "flush" and not drift) or quiet)                     and self._agg.turns():
            boundary = "long pause"
            if quiet:
                st["considered"] = True
        if boundary is None:
            continue
        in_window = time.time() < self._followup_deadline
        if boundary == "addressed command":
            if not in_window and len(self._agg.items) > 1:
                self._agg.items = self._agg.items[-1:]
        elif not in_window:
            self._agg.clear()
            continue
        elif not self._agg.items[-1].get("complete"):
            continue
        utt = self._agg.text()
        turns = list(self._agg.turns())
        if wake is not None and turns:
            turns[-1]["wake"] = wake[0]
        self._agg.clear()
        self._emit("live", "")
        with self._turn():
            self._emit("user", utt)
            if closes_conversation(utt):
                self._dismiss()
                continue
            self._respond(utt, turns=turns)


def _is_self_echo(self, heard: str) -> bool:
    """Ours or theirs? Half duplex should never need this — but a file
    replay, a shared output device, or a future full-duplex caller can all
    deliver our own voice back, and answering yourself does not stop."""
    if not self._last_spoken or not heard.strip():
        return False
    if (time.time() - self._last_spoken_at > self.SELF_ECHO_GRACE_S
            and not self.speaking.is_set()):
        return False

    def norm(t: str) -> str:
        return " ".join("".join(c for c in t.lower()
                                if c.isalnum() or c.isspace()).split())

    a, b = norm(heard), norm(self._last_spoken)
    if not a:
        return False
    return a in b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.65
