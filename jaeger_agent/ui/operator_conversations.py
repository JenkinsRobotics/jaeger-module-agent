"""Conversations operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
import threading
import uuid

def reset(self):
    """New chat keeps the old context/history and selects a fresh conversation."""
    with self.lock:
        self._idle()
        session = "chat-" + uuid.uuid4().hex
        self.store.add_conversation(session)
        return self.select_conversation(session)


def activity(self):
    return self.store.activity(session=self.session)


def conversation(self):
    with self.lock:
        from .schedules import annotate
        return {"state": self.snapshot(), "history": annotate(self, self.store.history(self.session)),
                "activity": self.activity(), "conversations": self.store.conversations()}


def export_conversation(self, session):
    """Export every saved exchange from the selected chat, never helper sessions."""
    with self.lock:
        if not session or session != self.session:
            raise ValueError("The conversation changed in another window. Review it before exporting.")
        records = self.store.export_conversations(session)
        if not records:
            raise ValueError("Conversation not found")
        return {"state": self.snapshot(), "history": records[0]["turns"],
                "activity": [], "conversations": self.store.conversations()}


def update_conversation(self, values):
    """Rename, pin or group a chat."""
    self.store.update_conversation(values.get("id"), name=values.get("name"), pinned=values.get("pinned"), folder=values.get("folder"))
    self.emit("conversation")
    return {"conversations": self.store.conversations()}


def delete_conversation(self, session):
    """Delete a chat for good. The open chat is left first, for the newest other one or a new one."""
    with self.lock:
        self._idle()
        if not isinstance(session, str) or session not in {c["id"] for c in self.store.conversations()}:
            raise ValueError("Conversation not found")
        if self.engine:
            # Switch and delete together on the engine's owner. A failed or
            # cancelled switch must leave the original conversation intact.
            rid, cancel = uuid.uuid4().hex, threading.Event()
            self.requests[rid] = cancel
            self.status = "switching"
            self.jobs.put_nowait(("delete", rid, session, cancel))
        else:
            self._delete_conversation(session)
    return {"conversations": self.store.conversations()}


def _delete_conversation(self, session):
    if session == self.session:
        others = [c["id"] for c in self.store.conversations() if c["id"] != session]
        target = others[0] if others else "chat-" + uuid.uuid4().hex
        self.store.add_conversation(target)
        if self.engine:
            self._switch_conversation(target)
        else:
            self.session = self.store.active_conversation(target)
    if self.runtime:
        self.runtime.clear_session(session)
    self.store.delete_conversation(session)
    self.emit("conversation")


def select_conversation(self, session):
    with self.lock:
        self._idle()
        if not isinstance(session, str) or session not in {c['id'] for c in self.store.conversations()}:
            raise ValueError("Conversation not found")
        if session == self.session:
            return {"ok": True, "session": session}
        if self.engine:
            # Voice switches on its owning worker, outside the service lock.
            rid, cancel = uuid.uuid4().hex, threading.Event()
            self.requests[rid] = cancel
            self.status = "switching"
            self.jobs.put_nowait(("switch", rid, session, cancel))
        else:
            self.session = self.store.active_conversation(session)
            self.error = None
            self.emit("conversation")
        return {"ok": True, "session": session}


def _switch_conversation(self, session):
    listening = self.microphone is not None
    self._close_microphone()
    try:
        # No new agent engine, model load or synthetic inference turn.
        self.engine.switch_session(session, self.engine.extra_prompt, warmup=False)
        self.engine.config = self.engine.config.model_copy(update={"session_key": session})
        with self.lock:
            self.session = self.store.active_conversation(session)
            self.error = None
        if listening:
            self._open_microphone(self.settings.voice.input_device)
    except Exception:
        self._shutdown_runtime()
        self.status = "error"
        raise
