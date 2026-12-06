"""The live conversation on one clock, for whoever follows it (docs/realtime_contract.md).

An avatar, a robot body or a recorder needs to know what the conversation is
doing *now*: who has the floor, what has been heard, which sound is coming
out and where in it the speaker is. The engine already says most of this in
its own events; this turns them into one small versioned vocabulary
(``realtime`` events) with every time on the same clock.

The clock is this process's monotonic clock in milliseconds (:func:`now_ms`).
It never goes back, it outlives an engine restart, and the audio tap and the
avatar's frame stream stamp with it too, so sound, picture and events line up.
"""
from __future__ import annotations

import json
import queue
import struct
import threading
import time
from collections import deque
from typing import Any, Callable, Iterator

import numpy as np

CONTRACT = "1.0"
_T0 = time.monotonic()

# The engine's own state words, as the five the contract names (and "paused").
_STATES = {"listening": "listening", "hearing you": "user_speaking", "transcribing": "thinking",
           "thinking": "thinking", "speaking": "speaking", "paused": "paused"}
_DROPPED = ("ignored", "dropped", "discarded", "not addressed")   # how the engine ends the name of a phrase it let go
_CUES = {"emotion": "emotion", "action": "gesture", "look": "gaze"}   # the body tool's words, as the contract's


def now_ms() -> float:
    """Milliseconds on the audio clock."""
    return round((time.monotonic() - _T0) * 1000, 1)


class Feed:
    """One writer, any number of readers. A reader that falls 512 items behind is let go (its stream ends and it
    connects again); the writer never waits."""

    def __init__(self, keepalive: Any = None) -> None:
        self.keepalive = keepalive
        self.readers: set[queue.Queue] = set()

    def write(self, item: Any) -> None:
        for reader in list(self.readers):
            try:
                reader.put_nowait(item)
            except queue.Full:
                self.readers.discard(reader)

    def read(self, first: Any = None, idle_s: float = 15.0) -> Iterator[Any]:
        """Items as they are written, after ``first``; the keepalive when nothing was for ``idle_s``."""
        reader: queue.Queue = queue.Queue(maxsize=512)
        self.readers.add(reader)
        try:
            if first is not None:
                yield first
            while reader in self.readers:
                try:
                    yield reader.get(timeout=idle_s)
                except queue.Empty:
                    if self.keepalive is not None:
                        yield self.keepalive
        finally:
            self.readers.discard(reader)


def frame(header: dict, sound: Any = None) -> bytes:
    """One frame of the audio tap: a 4-byte big-endian length, that many bytes of JSON, then ``header["bytes"]`` bytes
    of signed 16-bit little-endian mono sound."""
    body = b"" if sound is None else (np.clip(np.asarray(sound, dtype=np.float32), -1, 1) * 32767).astype("<i2").tobytes()
    head = json.dumps({**header, "bytes": len(body)}).encode()
    return struct.pack(">I", len(head)) + head + body


class Timeline:
    """What the engine is doing, said as ``realtime`` events. ``emit(kind, data)`` takes each one; ``labels()`` names
    the listening mode and voice a turn's figures belong to."""

    def __init__(self, emit: Callable[[str, dict], None], labels: Callable[[], dict] = dict,
                 latency_ms: float = 0.0) -> None:
        self._out, self._labels = emit, labels
        # ponytail: where the speaker is comes from when each chunk was handed to the output, not from the sound card's
        # own sample count. This is the knob for the card's delay (positive: the room hears it later). The duplex
        # device's callback can count samples if a measured drift ever needs it.
        self.latency_ms = latency_ms
        self.tap = Feed(frame({"type": "keepalive"}))
        self.lock = threading.RLock()
        self.state = ""
        self.turns: deque = deque(maxlen=200)
        self.dropped = self.cancelled = 0
        self._n = 0
        self._live: dict | None = None      # the utterance being spoken
        self._turn: dict = {}               # this turn's figures so far
        self._heard_at: float | None = None
        self._before = "listening"

    def emit(self, kind: str, /, **data: Any) -> dict:
        row = {"v": CONTRACT, "t_ms": now_ms(), **data}
        self._out(kind, row)
        return row

    def _state(self, state: str) -> None:
        if state != self.state:
            self._before, self.state = self.state or "listening", state
            self.emit("turn.state", state=state)

    # ── what the engine's own events mean ──────────────────────────────────
    def saw(self, kind: str, text: str, data: Any) -> None:
        with self.lock:
            if kind == "state":
                if text == "hearing you":
                    self._heard_at = now_ms()
                    self.emit("user.speech.start")
                if text.endswith(_DROPPED):
                    self.dropped += 1
                if text == "thinking":
                    self._turn["thought"] = True
                self._state(_STATES.get(text, "listening"))
            elif kind == "live":
                words = text.replace("▌", "").strip()
                if words:
                    self.emit("user.transcript.partial", text=words)
            elif kind == "user":
                self.emit("user.transcript.final", text=text)
            elif kind == "latency" and data is not None and text in ("First audio", "End-of-turn"):
                self._turn["first_audio_ms" if text == "First audio" else "endpoint_delay_ms"] = round(float(data), 1)
            elif kind == "turn":
                self._turn_over()

    def user_end(self, kept: bool, silence_ms: float = 0.0) -> None:
        """The person stopped. ``kept`` is False for a click too short to be a phrase; ``silence_ms`` is the quiet
        that had already passed when this was known."""
        with self.lock:
            self.emit("user.speech.end", kept=kept, silence_ms=silence_ms)
            if not kept and self.state == "user_speaking":
                self._state(self._before)

    def _turn_over(self) -> None:
        turn, self._turn = self._turn, {}
        thought, spoke = turn.pop("thought", False), turn.pop("spoke", False)
        if not (thought or spoke):
            return
        if turn.get("interrupted") and not spoke:      # cut before a sound of it was made
            turn["cancelled"] = True
            self.cancelled += 1
        self.turns.append(self.emit("turn.metrics", **{
            **self._labels(), "first_audio_ms": None, "endpoint_delay_ms": None, "interrupted": False,
            "reaction_ms": None, "cut_ms": None, "cancelled": False, **turn}))

    # ── the voice ──────────────────────────────────────────────────────────
    def chunk(self, text: str, sound: Any, rate: int) -> None:
        """A chunk has been handed to the output. Its place in the utterance, its words, its lip marks and its cues
        go out; so does the sound itself, to anyone reading the tap."""
        with self.lock:
            now, u = now_ms(), self._live
            if u is None:
                self._n += 1
                u = self._live = {"id": self._n, "rate": rate, "ms": 0.0, "end": 0.0, "chunks": [], "cut": None}
                self._turn["spoke"] = True
                self._state("speaking")
                self.emit("agent.speech.start", utterance=u["id"], rate=rate)
            if u["cut"] is not None:
                return
            ms = len(sound) * 1000 / rate
            at, offset = max(now, u["end"]), u["ms"]       # it starts when the one before it ends
            u["chunks"].append((at, offset, ms))
            u["ms"], u["end"] = offset + ms, at + ms
            head = {"utterance": u["id"], "text": text, "offset_ms": round(offset, 1), "duration_ms": round(ms, 1),
                    "play_at_ms": round(at + self.latency_ms, 1)}
            self.emit("agent.speech.chunk", **head, marks=[
                [round(a * 1000 + offset, 1), round(b * 1000 + offset, 1), mark] for a, b, mark in getattr(sound, "marks", ())])
            for cue in getattr(sound, "cues", ()):
                for key, value in cue["call"].items():
                    if key in _CUES:
                        self.emit("agent.cue", utterance=u["id"], kind=_CUES[key], value=value,
                                  offset_ms=round(offset + cue["at"] * 1000, 1),
                                  play_at_ms=round(at + cue["at"] * 1000 + self.latency_ms, 1))
            if self.tap.readers:
                self.tap.write(frame({"type": "audio", **head, "rate": rate, "samples": len(sound)}, sound))

    def position(self) -> float | None:
        """Milliseconds into the utterance that have come out of the speaker; None when nothing is being said."""
        with self.lock:
            u = self._live
            if u is None:
                return None
            if u["cut"] is not None:
                return u["cut"]
            t, at_ms = now_ms() - self.latency_ms, 0.0
            for at, offset, ms in u["chunks"]:
                if t >= at:
                    at_ms = offset + min(t - at, ms)
            return round(at_ms, 1)

    def cut(self, reason: str = "", reaction_ms: float | None = None) -> None:
        """The voice was stopped. Said at once, with where in the utterance it stopped, so a mouth closes now and
        not when the sound that was queued would have ended. ``reaction_ms``: from the person's voice to the stop."""
        with self.lock:
            u = self._live
            if u is None or u["cut"] is not None:
                if u is None and self.state in ("thinking", "speaking"):
                    self._turn["interrupted"] = True
                    self._state("interrupted")
                return
            at = u["cut"] = self.position()
            heard = self._heard_at
            if reaction_ms is None and heard is not None and u["chunks"] and heard >= u["chunks"][0][0]:
                reaction_ms = round(now_ms() - heard, 1)       # they began talking while she was
            reason = reason or ("barge" if reaction_ms is not None else "stop")
            self._turn.update(interrupted=True, cut_ms=at, reaction_ms=reaction_ms)
            self.emit("agent.speech.cut", utterance=u["id"], offset_ms=at, sample=round(at * u["rate"] / 1000),
                      reason=reason, reaction_ms=reaction_ms)
            self._state("interrupted")
            if self.tap.readers:
                self.tap.write(frame({"type": "cut", "utterance": u["id"], "offset_ms": at}))

    def end(self) -> None:
        """The utterance is over: all of it was heard, or it was cut (and that has been said)."""
        with self.lock:
            u, self._live = self._live, None
            if u is not None and u["cut"] is None:
                self.emit("agent.speech.end", utterance=u["id"], duration_ms=round(u["ms"], 1))

    # ── asked for, not pushed ──────────────────────────────────────────────
    def playback(self) -> dict:
        with self.lock:
            u = self._live
            return {"v": CONTRACT, "t_ms": now_ms(), "state": self.state or "listening",
                    "speaking": u is not None and u["cut"] is None, "utterance": u["id"] if u else None,
                    "position_ms": self.position(), "rate": u["rate"] if u else None, "latency_ms": self.latency_ms}

    def metrics(self) -> dict:
        with self.lock:
            turns = list(self.turns)
            return {"v": CONTRACT, **self._labels(), "turns": turns, "dropped": self.dropped,
                    "cancelled": self.cancelled, "interrupted": sum(1 for turn in turns if turn["interrupted"])}


__all__ = ["CONTRACT", "Feed", "Timeline", "frame", "now_ms"]
