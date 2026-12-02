"""Deterministic scene playback and human cue continuation.

Receives the existing engine explicitly; the facade owns resources and locks.
"""
from __future__ import annotations
import time
from .. import scene

def scene_status(self):
    return {"waiting": self._scene is not None, "expect": self._scene_expect if self._scene is not None else ""}


def continue_scene(self, text: str) -> None:
    """A human cue advances a waiting script, without falling through to a model turn."""
    with self._turn():
        self._scene_reply(text)


def perform(self, script, fit=None) -> None:
    """Perform a scene (:mod:`.scene`): its lines in the agent's own voice,
    no model, each with its moves on it as cues (``audio`` events whose
    sound has ``cues`` beside its ``marks``) for whoever plays the sound to
    make on the sound's clock. A bad scene raises before a word is said.
    ``fit`` is the body's say on each call a cue will make (see
    :func:`.scene.lines`): it may leave parts out, or refuse the scene."""
    lines = scene.lines(script, fit)
    with self._turn(), self._respond_lock:
        self._force_listen_evt.clear()
        self._emit("state", "speaking")
        said = self._scene_part(lines)
        if said and not self._force_listen_evt.is_set():
            # The lines join the conversation, so she can be answered.
            getattr(self.node_llm, "note", self.node_llm.remember)(scene.DIRECTION, said)
            self._emit("assistant", said,
                       {"display": True, "channels": ("speech",), "source": "scene"})
        self._emit("state", "listening")


def stage(self, script, fit=None) -> int:
    """From inside a turn (a tool the model called): take a scene to
    perform once this turn's reply has been spoken. Returns how many
    things it will voice; a bad scene, or one ``fit`` refuses (see
    :meth:`perform`), raises and stages nothing."""
    lines = scene.lines(script, fit)
    self._staged = lines
    return len(lines)


def _scene_part(self, lines) -> str:
    """Voice a scene up to the other person's next line, and return what
    was said. The rest waits for them: the next thing typed or heard is
    their line, and the scene goes on from it (:meth:`_scene_reply`)."""
    mine, theirs, rest = scene.part(lines)
    if mine:
        self._speak_scene(mine)
    waits = theirs is not None and not self._force_listen_evt.is_set()   # a scene that was cut is over
    self._scene, self._scene_expect = (rest, str(theirs)) if waits else (None, "")
    if waits:
        # ponytail: her part is over once the sound this turn made has had
        # time to play, counted from now (a player starts a scene's clips
        # when the last is voiced). A "played" message from the player if
        # a slow one is seen to run past it.
        self._scene_from = time.monotonic() + (0 if self.play else self._sounded)
        self._emit("scene", "listen", {"expect": self._scene_expect})
    return " ".join(line for line in mine if line)


def _scene_reply(self, said: str) -> None:
    """The other person has said their line in a waiting scene: go on."""
    with self._respond_lock:
        if self._scene is None:
            raise ValueError("There is no scene waiting for a cue")
        lines, expect, self._scene = self._scene, self._scene_expect, None
        self._force_listen_evt.clear()
        self._emit("scene", "heard", {"said": said, "expect": expect, "match": scene.match(expect, said)})
        self._emit("state", "speaking")
        mine = self._scene_part(lines)
        if mine:                      # both sides join the conversation
            getattr(self.node_llm, "note", self.node_llm.remember)(said, mine)
            self._emit("assistant", mine,
                       {"display": True, "channels": ("speech",), "source": "scene"})
        self._emit("state", "listening")


def end_scene(self) -> None:
    """Leave a scene that is waiting for the other person's line (Stop).
    What is said next is ordinary conversation again."""
    self._scene = None


def _speak_scene(self, lines) -> None:
    """Voice a scene's lines between ``scene`` "begin" and "end" events,
    so a player can hold the clips until every line is voiced."""
    self._emit("scene", "begin", {"lines": len(lines)})
    self._speak(lines)
    self._emit("scene", "end")
