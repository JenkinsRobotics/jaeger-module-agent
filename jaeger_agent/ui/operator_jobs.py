"""Jobs operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
import queue
import threading
import uuid
from ..core.cancellation import turn_cancellation
from ..core.runtime_store import TASK_CONTEXT
from .operator_state import ACTIVE_REQUEST, BusyError

def start(self):
    with self.lock:
        self._idle()
        self.channels.paused = False
        self.status, self.error = "starting", None
        self.jobs.put_nowait(("start", "", "", threading.Event()))
    self.emit("state", "starting")
    return {"ok": True, "status": "starting"}


def submit(self, text, *, kind="turn", session=None, goal_id="", task_session=None, work_id="", work_source="", request_id=None):
    if not isinstance(text, str) or not text.strip() or len(text) > 16000:
        raise ValueError("Send 1–16000 characters")
    with self.lock:
        if getattr(self, "maintenance", False):
            raise BusyError("An application update or restart is in progress")
        if session is not None and session != self.session:
            raise BusyError("The conversation changed in another window. Review it before sending.")
        if self.status not in {"ready", "working"}:
            raise BusyError("Choose a model and start the agent first")
        if len(self.requests) >= 16 or self.jobs.full():
            raise BusyError("The task queue is full")
        if goal_id:
            self.store.goal(goal_id)
        rid, cancel = request_id or uuid.uuid4().hex, threading.Event()
        self.store.task(rid, "operator", text, "queued", session=task_session or self.session,
                        goal_id=goal_id, kind="primary" if kind == "turn" else kind, work_id=work_id, work_source=work_source)
        self.requests[rid] = cancel
        try:
            self.jobs.put_nowait((kind, rid, text.strip(), cancel))
        except queue.Full:
            self.requests.pop(rid, None)
            self.store.task(rid, "operator", text, "failed", "The task queue is full")
            raise BusyError("The task queue is full") from None
    self.emit("queue", data={"request_id": rid})
    return {"ok": True, "request_id": rid}


def perform(self, script):
    if self.engine is None:
        raise BusyError('Start voice before performing a scene')
    from ..core.scene import beats
    beats(script)
    return self.submit(script, kind='scene')


def play(self, *, sound, rate, marks=(), cues=(), text=""):
    """Ready sound through the agent's mouth, in its turn like anything else she says. Stop cuts it."""
    if self.engine is None:
        raise BusyError("Turn voice on before playing sound")
    with self.lock:                   # the worker takes this lock before it looks for the clip
        result = self.submit(text.strip() or "[audio]", kind="play")
        self.clips[result["request_id"]] = dict(sound=sound, rate=rate, marks=marks, cues=cues, text=text)
    return result


def set_voice(self, previous):
    """The saved voice, on the thread that owns the voice (this one). Only the voice part opens again. A voice that
    cannot be opened leaves the one before it speaking, and the setting goes back to it."""
    if self.engine is None:
        return
    from . import settings
    from .avatar_selection import runtime_settings
    import json
    from ..core.timeline import CONTRACT, now_ms
    wanted, error = self.settings.voice.voice, ""
    try:
        self.engine.set_voice(runtime_settings(self.settings)[1].voice)
    except Exception as exc:
        error = str(exc)[:500]
        with self.lock:
            self.settings.voice.voice = previous
            settings.save(self.settings_path, self.settings)
        self.emit("settings")
    self.emit("voice", "failed" if error else "ready", {"voice": wanted, "error": error})
    self.realtime.write(("data: " + json.dumps({"type": "voice.changed", "v": CONTRACT, "t_ms": now_ms(), "voice": wanted,
                                                "ok": not error, "error": error}) + "\n\n").encode())


def stop(self):
    with self.lock:
        # Stop must not cause idle cadence to immediately queue more work.
        if not self.closed:
            self.cadence.store.configure({"enabled": False, "dispatch_ready": False})
            if self.settings.automation.enabled or self.settings.agent.helper_auto_followup:
                from . import settings
                self.settings.automation.enabled = False
                self.settings.agent.helper_auto_followup = False
                settings.save(self.settings_path, self.settings)
        self.deepthink.pause()
        self.channels.paused = True
        for cancel in self.requests.values():
            cancel.set()
        if self.runtime:
            current = self.store.task_by_id(self.current_request) if self.current_request else None
            self.runtime.interrupt(session_key=(current or {}).get("session") or self.deepthink.session or self.session)
        if self.engine:
            self.engine.force_listen()
            end_scene = getattr(self.engine, "end_scene", None)
            if end_scene:
                end_scene()
    self.avatar.stop()
    self.emit("state", "stopping")
    return {"ok": True}


def _work(self):
    self.work_metrics.start()
    self._credentials()
    self.channels.start()
    while True:
        try:
            job = self.jobs.get(timeout=1)
        except queue.Empty:
            try:
                self.dispatcher.tick()
            except Exception as exc:
                self.emit("schedule_error", str(exc))
            continue
        if job is None:
            break
        kind, rid, text, cancel = job
        token = ACTIVE_REQUEST.set(rid)
        task_token = TASK_CONTEXT.set(self.store.task_by_id(rid))
        with self.lock:
            self.current_request = rid
            self.chat_steers.discard(rid)
            task = self.store.task_by_id(rid)
            if kind == 'turn' and task:
                text = task['task']
                if not cancel.is_set():
                    self.store.task(rid, 'operator', text, 'running')
        try:
            if kind == "start":
                self._start_runtime()
            elif kind == "voice":
                set_voice(self, text)
            elif cancel.is_set():
                if not task or task['status'] != 'steered':
                    self.store.task(rid, "operator", text, "interrupted", "Cancelled before execution")
            elif kind == "channel":
                from .channel_work import run
                run(self, rid, cancel)
            elif kind == "deepthink":
                self.deepthink.run(rid, cancel)
            elif kind == "switch":
                self._switch_conversation(text)
            elif kind == "delete":
                self._delete_conversation(text)
            elif kind in ("read", "play"):
                self.status = "working"
                self.store.task(rid, "operator", text, "running")
                self.work_metrics.sample()
                with turn_cancellation(cancel):
                    if kind == "play":
                        self.engine.play_audio(**self.clips.pop(rid))
                    else:
                        self.engine.read_aloud(text)
                self.store.task(rid, "operator", text, "interrupted" if cancel.is_set() else "completed")
            else:
                self.status = "working"
                self.store.task(rid, "operator", text, "running")
                self.work_metrics.sample()
                self.emit("user", text, {"request_id": rid})
                with turn_cancellation(cancel):
                    if self.engine and kind != "helper_followup" and (not task or task["session"] == self.session):
                        if kind == "scene":
                            from ..body.tools import fitted
                            def fit(call):
                                body = self.avatar.body
                                if body is None:
                                    raise ValueError("No avatar attached")
                                kept, wrong = fitted(call, body.offers)
                                if wrong:
                                    raise ValueError("; ".join(wrong))
                                return kept
                            self.engine.perform(text, fit=fit)
                        elif kind == "cue":
                            self.engine.continue_scene(text)
                        else:
                            self.engine.send_text(text)
                        history = self.store.history(self.session, 1)
                        latest = history[-1] if history else {}
                        result_text = latest.get("answer", "")
                        outcome = latest.get("outcome", "interrupted" if cancel.is_set() else "completed")
                        if kind in {"scene", "cue"}:
                            result_text = "Waiting for a human cue" if self.engine.scene_status["waiting"] else "Scripted segment finished"
                            outcome = "interrupted" if cancel.is_set() else "completed"
                    else:
                        result = self.runtime.run_turn(text, session_key=(task or {}).get("session") or self.session,
                            on_delta=lambda delta: self.emit("delta", delta, {"request_id": rid}))
                        result_text = result.error or result.text
                        outcome = result.outcome
                        self.emit("assistant", result_text, {"request_id": rid, "outcome": outcome})
                self.store.task(rid, "operator", text, outcome, result_text)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self.emit("error", self.error)
            if rid:
                self.store.task(rid, "operator", text, "failed", self.error)
            else:
                self.status = "error"
                self._shutdown_runtime()
        finally:
            with self.lock:
                self.requests.pop(rid, None)
                self.clips.pop(rid, None)
                if kind == 'turn':
                    self.chat_steers.clear()
                if kind in {"turn", "scheduled", "scene", "cue", "read", "play", "switch", "delete", "deepthink", "channel", "helper_followup"} and self.runtime:
                    self.status = "working" if self.requests else "ready"
                self.current_request = ""
                self.work_metrics.sample()
            task = self.store.task_by_id(rid) if rid else None
            from .channel_work import finished
            finished(self, task)
            self.emit("queue" if task and task['status'] == 'steered' else "conversation" if kind in {"switch", "delete"} else "done",
                      data={"request_id": rid, "outcome": task["status"] if task else "completed"})
            ACTIVE_REQUEST.reset(token)
            TASK_CONTEXT.reset(task_token)
    self._shutdown_runtime()
