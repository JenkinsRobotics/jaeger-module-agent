"""Multimodal session controls, interruption and owned-resource shutdown.

Receives the existing engine explicitly; the facade owns resources and locks.
"""
from __future__ import annotations
from typing import Any
import numpy as np
from ..audio import Silent, Speaker
from ..outputs import (
    multimodal_output_scope,
)
from ..policy import (
    EARLY_DECODE_MS, FRAME_MS, MIN_SPEECH_MS, SILENCE_HANGOVER_MS, SILERO_CLOSE_P, SILERO_OPEN_P,
)
from . import duplex
from .nodes import dxr, AudioIO

# Settings > continuous listening, and where each knob acts. The timing of the turn
# itself is the duplex modes' own; structured and plain keep their tuned constants.
EVERY_MODE = ("speculative_hearing", "early_end_ms")
DUPLEX_MODES = ("method", "sustained_ms", "onset_ms", "cut_after_ms", "duck_percent", "backchannels",
                "neural_vad", "loudness_milli", "echo_guard", "echo_match_percent", "aec",
                "end_silence_ms", "early_decode_ms", "min_speech_ms", "start_percent", "end_percent")
NOT_HERE = ("hearing_window_s", "wake_word", "wake_after_s", "wake_words", "camera", "room_aware")


def configure_duplex(self, options: dict) -> dict:
    """Settings > continuous listening, live: checked whole (ValueError, and
    nothing changes), then applied. The next reply's interruption uses it."""
    self._duplex = duplex.validated(dict(options), self._duplex)
    _apply_duplex(self)
    return dict(self._duplex)


def _apply_duplex(self) -> None:
    o = self._duplex
    self._speculative = o["speculative_hearing"]
    self._early_end_at = max(1, o["early_end_ms"] // FRAME_MS)
    own_device = self.audio_mode in ("quasi", "full")
    self._hang = max(1, (o["end_silence_ms"] if own_device else SILENCE_HANGOVER_MS) // FRAME_MS)
    self._early_at = max(1, (o["early_decode_ms"] if own_device else EARLY_DECODE_MS) // FRAME_MS)
    self._minb = max(1, (o["min_speech_ms"] if own_device else MIN_SPEECH_MS) // FRAME_MS)
    self._open_p = o["start_percent"] / 100 if own_device else SILERO_OPEN_P
    self._close_p = o["end_percent"] / 100 if own_device else SILERO_CLOSE_P
    if self._io is not None:
        self._io.echo_cancellation = o["aec"]


def duplex_status(self) -> dict:
    """For Settings' continuous listening panel (GET /api/audio/duplex). ``supported``:
    this engine has its own echo-cancelling device (quasi/full), so the panel applies."""
    io = self._io
    return {
        "supported": io is not None, "audio_mode": self.audio_mode, "method": self._duplex["method"],
        "barge_mode": dxr.BARGE_MODE,
        "microphone_active": io is not None and not self._mic_muted.is_set() and not self._paused.is_set(),
        "speaking": self.speaking.is_set(), "ducked": io is not None and io.gain < 1.0,
        "capture_drops": 0, "sequence_gaps": 0, **self._duplex_stats,
        "options": dict(self._duplex),
        "applied": list(EVERY_MODE + (DUPLEX_MODES if io is not None else ())),
        "not_applied": list(NOT_HERE + (() if io is not None else DUPLEX_MODES)),
    }

def set_paused(self, paused: bool) -> None:
    """Pause or resume input without moving turn policy into a caller."""
    if paused:
        self._paused.set()
        self._in_speech = False
        self._frames = []
        self._residue = np.zeros(0, dtype=np.float32)
        self.drain_input()
        if self._agg is not None:
            self._agg.clear()
    else:
        self.drain_input()
        self._paused.clear()
    self._emit("state", "paused" if paused else "listening")


def open_duplex_device(self) -> bool:
    """Open the echo-cancelling 48 kHz device for quasi/full. Without pyaec
    the voice still starts: it says why, and goes on as structured (closed
    mic while she speaks, the app's own microphone and speaker)."""
    if dxr.pyaec is None:
        self._say(f"{self.audio_mode} audio needs the echo canceller (pyaec), which is not installed: "
                  "install jaeger-agent[multimodal-duplex]. Using structured audio instead.")
        self.audio_mode = "structured"
        self._agg = None
        if self._outputs_defaulted and self.play:
            self.outputs = [Speaker(self.config.output_device)]
        _apply_duplex(self)               # structured keeps its own timing
        return False
    self._say(f"opening 48 kHz AEC duplex device ({self.audio_mode} audio_mode)…")
    self._io = AudioIO(self.config.input_device, self.config.output_device).__enter__()
    # The duplex device is her speaker now: a second one on the same sound card would say it all twice.
    # Silent keeps the speaker's time, so the avatar and the realtime events stay in step.
    self.outputs = [Silent() if isinstance(out, Speaker) else out for out in self.outputs]
    _apply_duplex(self)
    return True


def set_barge_mode(self, mode: str) -> None:
    """Set the audio node's per-session floor policy."""
    if mode not in {"stop", "continue"}:
        raise ValueError("barge mode must be 'stop' or 'continue'")
    dxr.BARGE_MODE = mode
    self._emit("session", "Barge", mode)


def set_agentic_tools(self, enabled: bool) -> None:
    """Apply a mode change atomically at the next turn, not mid-answer."""
    runtime = getattr(self.node_llm, "runtime", None)
    if runtime is None or not hasattr(runtime, "agentic_tools"):
        raise RuntimeError("runtime does not support live agentic/chatbot switching")
    with self._mode_lock:
        self._pending_agentic_mode = bool(enabled)


def switch_session(self, session_key: str, extra_prompt: str = "", *,
                   voice: str | None = None, warmup: bool = True) -> None:
    """Move to another conversation with its own persona and voice.

    For an app with several characters: a session's system prompt is fixed
    when the session is first built, so each character gets its own key —
    and keeps its own conversation when the app comes back to it. ``voice``
    is the character's voice in the loaded voice module; left out, the
    voice stays as it is.
    ``warmup=False`` switches an Operator chat using the same persona/model;
    the next real turn restores that session through the existing runtime.
    """
    with self._floor:                 # never under a turn that is on its way
        if voice:
            self.node_tts.set_voice(voice)
        self.extra_prompt = extra_prompt.strip()
        self._scene = None            # a scene waiting for the other person belonged to the conversation being left
        self.node_llm.switch(session_key)
        if warmup:
            with multimodal_output_scope():
                self.node_llm.load(None, self._say, system_prompt=self._system_prompt())


def set_voice(self, voice: str) -> None:
    """Speak as ``voice`` from now on, between turns. ``provider:voice`` names another voice system: only the voice
    part is opened again, and the model, hearing and conversation stay as they are. A voice that cannot be opened
    raises and the one before it stays."""
    with self._floor:
        self.node_tts.set_voice(voice)
        self.tts = self.node_tts.tts
    self._emit("session", "Voice", voice)


def observe(self, events):
    """Send model/tool activity to the host's event observer before loading."""
    self.node_llm.runtime.start(events=events)


def update_persona(self, extra_prompt, *, voice=None):
    """Same primary agent and conversation, now speaking through another body."""
    with self._floor:
        if voice:
            self.node_tts.set_voice(voice)
        self.extra_prompt = extra_prompt.strip()
        self._scene = None
        with multimodal_output_scope():
            self.node_llm.runtime.update_persona(self.node_llm.session_key, self._system_prompt())


def prime(self, examples: Any) -> None:
    """Open the current conversation with example exchanges, each
    ``(what was said to the agent, what it answered, the tool calls that
    answer made)``, a call being ``(name, arguments, result)``. They are
    shown once, while the conversation is still empty; call it after
    :meth:`load` and after each :meth:`switch_session`.

    For an app whose every reply should start with a tool call (an avatar
    that shows a feeling). A small model follows the form of what is
    already in the conversation far more surely than an instruction:
    told only in its prompt, Gemma 4 E4B called the tool in 4 of 12
    fresh conversations and wrote the call out as words in the other 8,
    and whichever it did first it went on doing. With one example first
    it called the tool in 12 of 12 (2026-11-21).
    """
    with self._floor:
        self.node_llm.prime(examples)


def call_example(self, name: str, args: dict) -> str:
    """One call of tool ``name`` the way the loaded model writes its calls,
    for an app's prompt; empty when the model's call form is not known."""
    adapter = getattr(getattr(self.node_llm, "runtime", None), "adapter", None)
    show = getattr(adapter, "tool_call_example", None)
    return show(name, args) if show else ""


def report(self) -> dict:
    """What each part runs on right now: module, version, model, compute."""
    runtime = getattr(self.node_llm, "runtime", None)
    config = getattr(runtime, "config", None)
    return {
        "voice": dict(getattr(self.node_tts, "info", None) or {}),
        "hearing": dict(getattr(self.node_stt, "info", None) or {}),
        "agent": runtime.health() if hasattr(runtime, "health") else {},
        **{key: getattr(config, key)
           for key in ("ctx", "tools_enabled", "max_iterations") if hasattr(config, key)},
    }


def force_listen(self) -> None:
    """Cut current playback/generation and return the floor to input."""
    self._force_listen_evt.set()
    self.timeline.cut()               # said before anything else: a mouth closes now
    runtime = getattr(self.node_llm, "runtime", None)
    interrupt = getattr(runtime, "interrupt", None)
    if callable(interrupt):
        try:
            interrupt(session_key=self.node_llm.session_key)
        except OSError as exc:
            self._emit("status", f"Agent connection lost during interruption: {exc}")
    if self._io is not None:
        self._io.interrupt_playback()
    for out in self.outputs:
        out.stop()
    self._emit("state", "listening")


def close(self) -> None:
    """Stop owned workers/devices and close the injected runtime."""
    self._ear_stop.set()
    self._preview_stop.set()
    self._decoder.shutdown(wait=False)
    if self._ear_thread is not None:
        self._ear_thread.join(timeout=1.0)
    if self._preview_thread is not None:
        self._preview_thread.join(timeout=1.0)
    if self._io is not None:
        self._io.__exit__(None, None, None)
        self._io = None
    # The mmproj MTMD context is a native child of the llama model and
    # must be released first.  llama-cpp-python's handler has no public
    # close method, so the vision node owns this lifecycle boundary.
    close_vision = getattr(self.node_vision, "close", None)
    if callable(close_vision):
        close_vision()
    close = getattr(self.node_llm, "close", None)
    if callable(close):
        close()
