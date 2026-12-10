"""Speech synthesis and playback-clock presentation through configured outputs.

Receives the existing engine explicitly; the facade owns resources and locks.
"""
from __future__ import annotations
import inspect
import queue
import threading
import time
import numpy as np
from .. import outputs, scene
from ..context import (
    is_stock_hallucination,
    SELF_ECHO_WINDOW_S,
    TurnAnnotator,
    _SELF_VOICE,
)
from ..policy import (
    FRAME_MS,
    SAMPLE_RATE,
    TTS_RATE,
)
from . import duplex
from .nodes import dxr

def _say(self, msg: str) -> None:
    print(f"[gemma-multimodal] {msg}", flush=True)
    self._emit("status", msg)


def sample_rate(self) -> int:
    """The rate of the sound in ``audio`` events and from :meth:`synth`."""
    return getattr(self.node_tts, "sample_rate", TTS_RATE)


def synth(self, text: str, *, voice: str | None = None):
    """One line through the voice alone — no model, no turn, no events.
    Yields the voice module's chunks (sound, with ``marks`` for the lips),
    in the set voice or, for this line, in ``voice``. It waits for a turn
    that is on its way: the voice makes one sound at a time."""
    with self._floor:
        yield from self.node_tts.synth(text, **({"voice": voice} if voice else {}))


def read_aloud(self, text: str) -> None:
    """Replay plain text through the existing voice and avatar outputs.

    No model call, scene parsing, tools or conversation mutation.
    """
    with self._turn(), self._respond_lock:
        self._force_listen_evt.clear()
        self._emit("state", "speaking")
        try:
            self._speak(text)
        finally:
            self._emit("state", "listening")


def play_audio(self, sound, rate: int, *, marks=(), cues=(), text: str = "") -> None:
    """Ready sound through the same mouth as her own voice: the same outputs, the same realtime events, and it
    stops when she is cut. ``sound`` is mono float32 at ``rate`` Hz (brought to the voice's own rate here);
    ``marks`` are its lip marks ``[start_s, end_s, kind]`` and ``cues`` its moves
    ``{"at": seconds, "call": {...}}``, both from the sound's start; ``text`` is what it says, for captions.
    No model, no tools, and the conversation is not changed."""
    clip = np.asarray(sound, dtype=np.float32).reshape(-1)
    own = self.sample_rate
    if rate != own and len(clip):
        try:
            from scipy.signal import resample_poly
        except ImportError as exc:
            raise RuntimeError(
                f"scipy is required to play {rate} Hz sound through a {own} Hz voice; install jaeger-agent[multimodal]"
            ) from exc
        clip = resample_poly(clip, own, rate).astype(np.float32)
    if not len(clip):
        raise ValueError("There is no sound to play")
    clip = clip.view(scene.Clip)
    clip.marks, clip.cues, clip.text = [list(mark) for mark in marks], list(cues), text
    with self._turn(), self._respond_lock:
        self._force_listen_evt.clear()
        self._emit("state", "speaking")
        try:
            self._speak([clip])
        finally:
            self._emit("state", "listening")


def _said(line) -> str:
    """The words of a thing to voice; ready sound says what it was given as its text."""
    return getattr(line, "text", "") if isinstance(line, np.ndarray) else str(line)


def feel(self, feeling: str) -> None:
    """How she feels, for the rest of this turn. A body's tool says it when
    the body has taken the feeling, and the voice is told with every line
    after, so a voice that can act on it sounds as the face looks."""
    self._feeling = str(feeling or "")
    self._emit("feeling", self._feeling)


def _voice(self, text: str):
    """The line from the voice, with the feeling when the voice has a
    place for one."""
    synth = self.node_tts.synth
    if self._feeling and "feeling" in inspect.signature(synth).parameters:
        return synth(text, feeling=self._feeling)
    return synth(text)


def _sound_of(self, line):
    """A line's sound from the voice, chunk by chunk; a scene's line whole,
    with its cues on it."""
    if isinstance(line, np.ndarray):      # ready sound (play_audio): it is its own one chunk
        return [line]
    if isinstance(line, scene.Line):
        for cue in line.cues:             # a feeling set before the line is the line's; one put on a word is a move
            if cue.get("emotion") and not cue.get("on") and not cue.get("share"):
                self.feel(cue["emotion"])
        return scene.voiced(line, self._voice, self.sample_rate)
    return self._voice(line)


def _first_audio(self) -> None:
    if self._turn_t0 is not None:
        self._emit("latency", "First audio",
                   (time.perf_counter() - self._turn_t0) * 1000)
        self._turn_t0 = None


def _speak_duplex(self, sentences) -> None:
    """03/04's continuous-watch speak on the engine-owned device: mic LIVE
    throughout, barge per dxr.BARGE_MODE and the Settings method
    (core/multimodal/duplex.py), self-voice fingerprinted. What they said
    over her, once she stops for it, is heard next (``_barge_tail``)."""
    if self._force_listen_evt.is_set():
        return
    self._last_spoken = ""
    self._last_spoken_at = time.time()
    self.speaking.set()
    io = self._io
    io.clear_barge()
    vad = self._barge_vad
    if vad is not None and hasattr(vad, "reset"):
        vad.reset()
    threshold = self._duplex["echo_match_percent"] / 100
    decider = duplex.BargeDecider(
        self._duplex, probability=getattr(vad, "probability", None),
        own_voice=lambda pcm: duplex.matches_own_voice(pcm, self._echo_ref, threshold))
    played: list[np.ndarray] = []
    rate = getattr(self.node_tts, "sample_rate", TTS_RATE)
    state = {"barged": False, "stop": False, "tail": []}
    stats = self._duplex_stats

    def _cut() -> None:
        if state["barged"] or state["stop"]:
            return
        io.interrupt_playback()
        io.gain = 1.0
        state["barged"] = True
        state["tail"] = list(decider.chunks)
        stats["interruptions"] += 1
        for out in self.outputs:          # a Silent pacing the reply wakes now
            out.stop()
        self.timeline.cut("barge", decider.heard_ms)

    def _heard(future) -> None:
        try:
            words = future.result()
        except Exception:
            return
        if state["stop"] or is_stock_hallucination(words or "", None):
            return
        for action in decider.judge(words, self._last_spoken):
            if action == "cut":
                _cut()

    def _watch() -> None:
        while not state["stop"]:
            try:
                fr = io.q.get(timeout=0.05)
            except queue.Empty:
                continue
            f1 = fr.reshape(-1)
            if (
                not self._closing
                and not self._paused.is_set()
                and self.audio_mode == "full"
                and self._seng is not None
            ):
                self._seng.feed(f1)
                self._sgov.observe(f1)
            stats["packets"] += 1
            if state["barged"]:
                state["tail"].append(f1)  # what they go on saying while she stops
                continue
            if (self._closing or self._paused.is_set() or self._mic_muted.is_set()
                    or dxr.BARGE_MODE != "stop"):
                continue
            for action in decider.feed(f1):
                if action == "cut":
                    _cut()
                elif action == "duck":
                    io.gain = self._duplex["duck_percent"] / 100
                    stats["ducks"] += 1
                elif action == "unduck":
                    io.gain = 1.0
                elif action == "listen":
                    try:
                        self._decoder.submit(self.node_stt.transcribe, decider.speech).add_done_callback(_heard)
                    except RuntimeError:  # closing: the decoder is shut
                        pass

    w = threading.Thread(target=_watch, daemon=True)
    w.start()
    try:
        for text in sentences:
            if state["barged"] or self._force_listen_evt.is_set():
                break
            said = _said(text)
            self._last_spoken = f"{self._last_spoken} {said}".strip()
            for chunk24 in self._sound_of(text):
                if state["barged"] or self._force_listen_evt.is_set():
                    break
                self._first_audio()
                played.append(chunk24)
                self._echo_ref = duplex.remember(self._echo_ref, chunk24, rate)
                self._sounded += len(chunk24) / rate
                self._emit("audio", said, chunk24)
                if self.play:
                    io.play_chunk(chunk24, rate)
                for out in self.outputs:
                    out.play(chunk24, rate)
                if not (state["barged"] or self._force_listen_evt.is_set()):
                    self.timeline.chunk(said, chunk24, rate)
        while (self.play and io.is_playing() and not state["barged"]
               and not self._force_listen_evt.is_set()):
            time.sleep(0.02)
        time.sleep(0.1)
    finally:
        state["stop"] = True
        w.join(timeout=0.5)
        io.gain = 1.0                     # the next reply starts at full voice
        stats["echo_cuts_blocked"] += decider.blocked
        stats["backchannels"] += decider.backchannels
        self.timeline.end()
        if played:
            try:
                from scipy.signal import resample_poly
            except ImportError as exc:
                raise RuntimeError(
                    "scipy is required for duplex self-voice rejection; "
                    "install jaeger-agent"
                ) from exc
            a16 = resample_poly(np.concatenate(played), up=SAMPLE_RATE, down=rate)
            _SELF_VOICE["fp"] = TurnAnnotator.fingerprint(
                a16.astype(np.float32))
            _SELF_VOICE["until"] = time.time() + SELF_ECHO_WINDOW_S
        if state["barged"] and state["tail"]:
            self._barge_tail = state["tail"]  # the ear hears it before anything newer
        self.speaking.clear()
        self._last_spoken_at = time.time()


def _speak(self, text) -> None:
    """Faithful port of the shipped companion's speak() — the solved setup.

    ``text`` is the whole reply, or an iterable that hands out its
    sentences as the model finishes them (each is voiced on its own, so
    the first one is heard while the rest is still being written).

    Everything here exists because its absence was once a live bug:

    * capture closes for SYNTHESIS as well as playback (`paused_capture`
      wrapped the whole generator) — the flag goes up before Kokoro runs;
    * the input queue is DRAINED on entry and again on exit, so audio that
      leaked in around the closure is discarded, not transcribed later —
      the backlog behind the self-conversation loop;
    * chunk N plays while chunk N+1 is still generating, which is the
      difference between speech that starts in ~1s and a mute app that is
      "synthesising";
    * 120 ms after the last sample, because the room keeps saying it after
      the speaker stops.
    """
    if not text or self._force_listen_evt.is_set() or self._gone():
        return
    sentences = [text] if isinstance(text, str) else text
    # A sentence's expression cues leave its words here and ride on its sound (outputs.cued).
    sentences = (outputs.cued(line) if type(line) is str else line for line in sentences)
    if self._io is not None:
        return self._speak_duplex(sentences)
    self._last_spoken = ""
    self._last_spoken_at = time.time()
    self.speaking.set()
    if self.half_duplex:
        self.drain_input()
    started = False
    rate = getattr(self.node_tts, "sample_rate", TTS_RATE)
    try:
        for sentence in sentences:
            if self._force_listen_evt.is_set():
                break
            said = _said(sentence)
            self._last_spoken = f"{self._last_spoken} {said}".strip()
            for chunk in self._sound_of(sentence):
                if self._force_listen_evt.is_set():
                    break
                self._first_audio()
                self._sounded += len(chunk) / rate
                self._emit("audio", said, chunk)
                for out in self.outputs:
                    if self._force_listen_evt.is_set():
                        break             # cut while the chunk before was being heard: this one is not started
                    out.play(chunk, rate)
                if not self._force_listen_evt.is_set():
                    self.timeline.chunk(said, chunk, rate)    # now, as the output takes it: the events keep its clock
                started = True
        if started and self.outputs:
            for out in self.outputs:
                out.wait()
            time.sleep(0.12)           # let the speaker and the room drain
    finally:
        if self.half_duplex:          # an open mic may be hearing someone
            self._in_speech = False
            self._frames = []
            self._pre.clear()
            self._residue = np.zeros(0, dtype=np.float32)
            self.drain_input()
        self.timeline.end()
        self.speaking.clear()
        self._last_spoken_at = time.time()
