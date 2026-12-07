"""Turn taking, conversational response policy and runtime input.

Receives the existing engine explicitly; the facade owns resources and locks.
"""
from __future__ import annotations
import queue
import threading
import time
import numpy as np
from .. import context as ctx
from ..context import (
    CONTEXT_PROMPT_ADDON,
    HOLD_MAX_S,
    is_echo_garble,
    is_own_voice_echo,
    is_stock_hallucination,
    llm_user_text,
)
from ..events import _TurnShim
from ..outputs import (
    DYNAMIC_OUTPUT_PROMPT, StreamedSpeech, expression_prompt, decide_output,
    multimodal_output_scope,
)
from ..policy import (
    SAMPLE_RATE,
    SILENCE_HANGOVER_MS,
    SYSTEM_PROMPT,
    _match_wake,
    agent_asked_question,
    closes_conversation,
    committed_user_text,
    followup_window,
    is_non_speech,
    turn_started_in_followup,
)
from .nodes import dxr
SCENE_GRACE_S = 0.5

def send_text(self, text: str) -> None:
    """Typed input skips the wake gate: typing IS addressing it.

    FULL DUPLEX APPLIES TO EVERY INPUT: with duplex audio pipeline this can arrive
    while the agent is speaking. A typed message is an explicit
    interruption, so it follows the same floor policy as voice —
    dxr.BARGE_MODE stop cuts playback and answers; continue lets the agent
    finish, then answers (the respond lock serializes the brain)."""
    text = text.strip()
    if not text or self._closing:
        return
    if self.speaking.is_set() and dxr.BARGE_MODE == "stop":
        self.force_listen()
    with self._turn(cut=not self.half_duplex):
        self._emit("user", text)
        if closes_conversation(text):
            self._dismiss()
            return
        if self._scene is not None:   # their line in a scene that was waiting for it
            self._scene_reply(text)
            return
        self._respond(text, input_modality="text")


def _carry_on(self, audio: np.ndarray) -> None:
    """``audio`` is the first part of what they are still saying: it is
    kept, and heard as one with the rest."""
    self._joining = True
    if (not self.half_duplex and dxr.BARGE_MODE == "stop"
            and (self._floor.locked() or self._respond_lock.locked())):
        self.force_listen()           # as a finished phrase cuts in on an open mic
    with self._floor:                 # after whatever was said before it
        self._carry.append(audio)


def _take_carry(self) -> list:
    if self._joining:                 # an answer they went on over is being
        with self._floor:             # dropped: its sound comes first
            pass
    carried, self._carry, self._joining = self._carry, [], False
    return carried


def _on_turn(self, audio: np.ndarray, early=None, mark: int | None = None,
             judged: threading.Event | None = None) -> None:
    """One phrase, from its sound to its answer: the five stages. ``mark``
    and ``judged`` come with a phrase that has a thread of its own
    (:meth:`_heard`); ``early`` is the pass that started before the
    endpoint, with how much carried sound it heard."""
    if mark is not None and self._speech_n != mark:
        # They had gone on before this was even made out: it is heard
        # with the rest, in one pass.
        if early is not None:
            early[0].cancel()
        self._carry_on(audio)
        return
    carried = self._take_carry()
    if carried:                           # they had only paused: it is one thing they said
        audio = np.concatenate([*carried, audio])
    t_end = time.perf_counter()
    self._emit("latency", "Speech detected",
               (time.time() - self._started) * 1000)
    self._emit("latency", "End-of-turn", float(SILENCE_HANGOVER_MS))
    self._emit("state", "transcribing")

    self._preview_decoded = 0
    if early is not None and early[1] == len(carried):
        heard = early[0].result()
    else:
        # ponytail: a joined sentence whose first part came late loses the
        # early pass's head start; start it again here if that wait shows.
        if early is not None:
            early[0].cancel()
        heard = self.node_stt.transcribe(
            audio, **({} if mark is None else
                      {"abort": lambda: self._speech_n != mark}))
    if mark is not None and self._speech_n != mark:
        # They went on while this was being made out (the pass stops as
        # soon as they do): it is heard with the rest.
        self._carry_on(audio)
        return
    if not heard:
        self._emit("state", "no words — ignored")
        return
    self._emit("live", heard)

    annot = None
    if self.annotator is not None:
        shim = _TurnShim(audio, self._started,
                         int(len(audio) / SAMPLE_RATE * 1000))
        annot = self.annotator.annotate(shim, heard, self._prev_end["t"])
        self._prev_end["t"] = time.time()
        for bad, kind, note in (
                (is_stock_hallucination(heard, annot.get("wpm")),
                 "environment", "silence artifact — dropped"),
                (is_echo_garble(heard, annot.get("wpm")),
                 "self", "echo garble — dropped"),
                (is_own_voice_echo(annot.get("voiceprint"),
                                   self._started),
                 "self", "own voice — dropped")):
            if bad:
                self._emit(kind, heard)
                self._emit("state", note)
                self._emit("live", "")
                return

    # The ordered fingerprint stack above is authoritative. Keep the
    # playground's text-similarity check as a final backstop for plain
    # mode and replay/shared-device callers.
    if self._is_self_echo(heard):
        self._emit("self", heard)
        self._emit("state", "heard itself — discarded")
        return

    if is_non_speech(heard):            # stage 2: environment
        self._emit("environment", heard)
        self._emit("state", "environment — ignored")
        self._emit("live", "")
        return

    in_window = (not self.config.wake_required
                 or turn_started_in_followup(self._started,
                                             self._followup_deadline))
    hit = _match_wake(heard)            # stage 4: addressed to us?
    if hit is None and not in_window:
        self._emit("overheard", heard)
        self._emit("state", "overheard — not addressed")
        self._emit("live", "")
        return

    # A scene that waits takes their line as it was said: held, it would
    # go to the model when the hold ran out and the scene would wait on.
    if (annot is not None and hit is None and in_window
            and annot.get("holding") and self._scene is None):
        self._hold["text"] = (self._hold["text"] + " " + heard).strip()
        self._hold["deadline"] = time.time() + HOLD_MAX_S
        self._hold["turns"].append(annot)
        self._emit("state", "HOLDING — you seem mid-thought")
        self._emit("live", self._hold["text"])
        return

    command = hit[1] if hit is not None else heard
    if hit is not None:
        self._turns = 0
        self._emit("session", "Wake", f"\u2713 heard {hit[0]!r}")
        if annot is not None:
            annot["wake"] = hit[0]
    self._followup_deadline = 0.0
    if not command:                       # wake phrase and nothing else
        self._emit("live", "")
        self._emit("status", f"{hit[0]} — listening…")
        self._followup_deadline = time.time() + followup_window(turns=1)
        return

    turns = self._hold["turns"] + ([annot] if annot else [])
    if self._hold["text"]:
        command = (self._hold["text"] + " " + command).strip()
        heard = (self._hold["text"] + " " + heard).strip()   # shown whole too
        self._hold = {"text": "", "deadline": 0.0, "turns": []}
    if self._scene is not None and time.monotonic() < self._scene_from - SCENE_GRACE_S:
        # Her own part of the scene is still being played: her voice in
        # the mic, or someone over her, is not their line.
        self._emit("state", "said over her line in the scene — ignored")
        self._emit("live", "")
        return
    if judged is not None:
        judged.set()                      # the next phrase may be made out while this one is answered
    # An open mic: the reply this was said over gives way first.
    with self._turn(cut=not self.half_duplex):
        self._emit("user", committed_user_text(heard, command))
        self._emit("live", "")
        if closes_conversation(command):    # conversation is a state
            self._dismiss()
        elif self._scene is not None:       # their line in a scene that was waiting for it
            self._scene_reply(command)
        else:
            self._answer_heard(command, mark, t_end, turns, audio)


def _answer_heard(self, command: str, mark: int | None, t_end: float | None,
                  turns: list, audio: np.ndarray | None = None) -> None:
    """Answer what was heard. Until her first sound they may go on
    (:meth:`_picked_up`); then no answer is given, and its sound is kept
    to be heard as one with what they say next (a held thought, which has
    no sound left, goes back to being held)."""
    self._mark, self._answering = mark, command
    try:
        self._respond(command, t_end, turns=turns)
    finally:
        if self._gone():
            if audio is not None:
                self._carry.append(audio)
                self._joining = True
            else:
                self._hold = {"text": command, "turns": list(turns),
                              "deadline": time.time() + HOLD_MAX_S}
        self._mark, self._answering = None, ""


def _respond(
    self,
    command: str,
    t_end: float | None = None,
    turns: list | None = None,
    *,
    input_modality: str = "speech",
) -> None:
    t_end = time.perf_counter() if t_end is None else t_end
    with self._respond_lock:
        self._respond_locked(command, t_end, turns, input_modality=input_modality)


def _respond_locked(
    self,
    command: str,
    t_end: float,
    turns: list | None,
    *,
    input_modality: str = "speech",
) -> None:
    self._force_listen_evt.clear()
    if self._gone():                  # they went on before she began
        self._emit("state", "listening")
        return
    self._staged = None
    with self._mode_lock:
        enabled, self._pending_agentic_mode = self._pending_agentic_mode, None
    if enabled is not None:
        runtime = getattr(self.node_llm, "runtime", None)
        runtime.agentic_tools = enabled
        self.config = self.config.model_copy(
            update={"output_mode": "dynamic" if enabled else "speech"}
        )
    self._emit("state", "thinking")
    image, self._pending_image = self._pending_image, None
    user_text = command
    if self.audio_mode != "plain" and turns and ctx.STRUCTURED_CONTEXT:
        user_text = llm_user_text(command, turns, "turn")
    if self.config.output_mode == "dynamic":
        modality = "text" if input_modality == "text" else "speech"
        user_text = f"[input: {modality}]\n{user_text}"
    if self.manner:
        user_text = f"[manner: {self.manner}]\n{user_text}"
    # the exact payload the agent receives — context line and all — so
    # the GUI can show what was SUBMITTED, not just what was heard
    self._emit("submitted",
               user_text + ("  [+image]" if image is not None else ""))
    self._turn_t0 = t_end
    modality = "text" if input_modality == "text" else "speech"
    # Speak each sentence as soon as it is written — the voice runs beside
    # the model instead of waiting for the whole reply.
    sentences: queue.Queue = queue.Queue()
    speaker: threading.Thread | None = None
    stream = None
    if getattr(self.node_llm, "streams", False) and self.config.output_mode != "text":
        stream = StreamedSpeech(mode=self.config.output_mode, input_modality=modality,
                                cues=self.config.expression_cues)

    started = False

    def on_delta(piece: str) -> None:
        nonlocal speaker, started
        if not started:
            started = True
            self._emit("latency", "First token", (time.perf_counter() - t_end) * 1000)
        for sentence in stream.feed(piece):
            if speaker is None:
                self._emit("latency", "First words", (time.perf_counter() - t_end) * 1000)
                self._emit("state", "speaking")
                speaker = threading.Thread(target=speak_all, daemon=True)
                speaker.start()
            sentences.put(sentence)

    failed: list[BaseException] = []

    def speak_all() -> None:
        try:
            self._speak(iter(sentences.get, None))
        except Exception as exc:      # a voice failure must reach the turn
            failed.append(exc)

    with multimodal_output_scope():
        reply = (self._answer(user_text, image) if stream is None
                 else self._answer(user_text, image, on_delta))
    if self._force_listen_evt.is_set() or self._gone():
        if speaker is not None:
            sentences.put(None)
            speaker.join()
        self._emit("state", "listening")
        return
    decision = decide_output(
        mode=self.config.output_mode, input_modality=modality, reply=reply,
        cues=self.config.expression_cues)
    self._remember(command, reply)
    self._emit("latency", "Reply ready", (time.perf_counter() - t_end) * 1000)
    self._emit(
        "session",
        "Output",
        "+".join(decision.channels).upper() if decision.channels else "SILENT",
    )
    self._emit(
        "assistant",
        decision.display_text,
        {
            "display": bool(decision.display_text),
            "channels": decision.channels,
            "source": decision.source,
        },
    )
    if speaker is not None:
        sentences.put(stream.rest(decision.speech_text) or None)
        sentences.put(None)
        speaker.join()
        if failed:
            raise failed[0]
        self._emit("latency", "Spoken", (time.perf_counter() - t_end) * 1000)
    elif decision.speech_text:
        self._emit("state", "speaking")
        self._speak(decision.speech_text)
        self._emit("latency", "Spoken", (time.perf_counter() - t_end) * 1000)
    else:
        self._emit("latency", "Spoken", None)
    staged, self._staged = self._staged, None
    if staged and not self._force_listen_evt.is_set():
        self._scene_part(staged)      # the scene a tool staged this turn
    self._emit("state", "listening")
    self._turns += 1
    visible_reply = decision.display_text or decision.speech_text or reply
    win = followup_window(turns=self._turns,
                          agent_asked=agent_asked_question(visible_reply))
    self._followup_deadline = time.time() + win
    self._emit("session", "Mode",
               f"FOLLOW-UP \u2014 {win:.0f}s, no wake phrase needed")


def _system_prompt(self) -> str:
    system = SYSTEM_PROMPT + (
        CONTEXT_PROMPT_ADDON
        if ctx.STRUCTURED_CONTEXT and self.audio_mode != "plain" else "")
    if self.extra_prompt:
        system = f"{system}\n{self.extra_prompt}"
    if self.config.output_mode == "dynamic":
        system = f"{system}{DYNAMIC_OUTPUT_PROMPT}"
    if self.config.expression_cues:
        offers = getattr(self, "expression_offers", None)      # set by whoever gave this engine a body
        system = f"{system}{expression_prompt(offers() if callable(offers) else offers)}"
    sounds = getattr(self.node_tts, "sounds", lambda: [])()
    if sounds:                        # the voice plays a real recording for each: a laugh that is a laugh, not the word
        tags = ", ".join(f"[{s}]" for s in sounds[:8])
        system = (f"{system}\nYour voice makes these sounds for real: {tags}. Where you would laugh, sigh or gasp, write "
                  f"that tag on its own in your reply. Use one when something is really funny or moving, not in every "
                  f"reply, and never write \"haha\".")
    return system


def _answer(self, user_text: str, image, on_delta=None) -> str:
    system = self._system_prompt()
    content = self.node_vision.content(user_text, image)
    if on_delta is None:
        return self.node_llm.answer(content, system)
    return self.node_llm.answer(content, system, on_delta)


def _remember(self, user_text: str, reply: str) -> None:
    """Fallback history only; the AgentRuntime implementation is a no-op."""
    self.node_llm.remember(user_text, reply)


def _history(self) -> list:
    return self.node_llm.history


def _tick_hold(self) -> None:
    """An abandoned held thought eventually gets its answer (HOLD_MAX_S).
    As with a phrase (:meth:`_finish_phrase`), a closed mic answers it
    here and an open one gives the turn a thread of its own, so whoever
    brings the sound is not kept waiting for the reply."""
    if self._hold["text"] and time.time() >= self._hold["deadline"]:
        text, turns = self._hold["text"], self._hold["turns"]
        self._hold = {"text": "", "deadline": 0.0, "turns": []}
        if not self._apart:
            return self._held(text, turns)
        threading.Thread(target=self._held, args=(text, turns, True),
                         daemon=True, name="held-turn").start()


def _held(self, text: str, turns: list, alone: bool = False) -> None:
    """Answer a held thought whose rest never came."""
    try:
        with self._turn():
            self._emit("user", text)
            self._emit("live", "")
            self._answer_heard(text, self._speech_n if self._apart else None, None, turns)
    except Exception:
        if not alone:                 # on its own thread nobody is waiting,
            raise                     # and the turn has said what failed


def _dismiss(self) -> None:
    """Speak goodbye, then clear state and re-arm the wake gate."""
    if self._closing:
        return
    self._closing = True
    self._scene = None
    try:
        self._emit("assistant", "Goodbye.")
        self._emit("state", "speaking")
        self._speak("Goodbye.")
        self.node_llm.clear()
        self._turns = 0
        self._followup_deadline = 0.0
        self._hold = {"text": "", "deadline": 0.0, "turns": []}
        if self._agg is not None:
            self._agg.clear()
        if self._seng is not None:
            self._seng.reset()
        self._emit("session", "Mode", "WAKE \u2014 say the wake phrase")
        self._emit("session", "Wake", "\u2014")
        self._emit("state", "listening")
    finally:
        self._closing = False
