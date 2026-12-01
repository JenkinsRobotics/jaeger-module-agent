"""Operator services around one existing AgentRuntime; no second agent engine."""
from __future__ import annotations

from collections import deque
from contextlib import nullcontext
from contextvars import ContextVar
import importlib.metadata
import os
from pathlib import Path
import queue
import shutil
import threading
import time
import uuid

from ..core.cancellation import turn_cancellation
from ..core.integrations import Integrations
from ..core.runtime_store import RuntimeStore, TASK_CONTEXT
from ..core.workspace import DefaultWorkspace, bind
from . import settings as config


ACTIVE_REQUEST = ContextVar("operator_request", default="")


class BusyError(RuntimeError):
    pass


class Operator:
    def __init__(self, root: Path, *, runtime_factory=None, devices=None, background=True):
        self.root = root.expanduser().resolve()
        self.layout = DefaultWorkspace(self.root).create()
        self.layout.credentials_dir = self.root / "credentials"
        bind(self.layout)
        self.settings_path = self.root / "operator.json"
        self.settings = config.load(self.settings_path)
        self.store = RuntimeStore(self.layout.memory_dir / "runtime.sqlite3")
        self.store.recover_tasks()
        self.integrations = Integrations(self.settings.integrations)
        self.runtime_factory = runtime_factory
        self.device_source = devices or (lambda: [])
        self.runtime = self.engine = None
        from .avatar import AvatarView
        self.avatar = AvatarView(self.settings.avatar)
        self.current_request = ""
        self.microphone = None
        self.audio_stop = threading.Event()
        from .dictation import Dictation
        self.dictation = Dictation()
        self.audio_thread = None
        self.status, self.error = "stopped", None
        if not self.store.conversations():
            self.store.add_conversation("robot")
        self.session = self.store.active_conversation()
        if self.session not in {c["id"] for c in self.store.conversations()}:
            self.session = self.store.active_conversation(self.store.conversations()[0]["id"])
        self.lock = threading.RLock()
        self.events = deque(maxlen=1000)
        self.event_id = 0
        self.listeners = set()
        self.jobs = queue.Queue(maxsize=16)
        self.requests: dict[str, threading.Event] = {}
        self.closed = False
        self.worker = None
        if background:
            self.worker = threading.Thread(target=self._work, name="jaeger-primary", daemon=True)
            self.worker.start()

    def emit(self, event, text="", data=None):
        with self.lock:
            self.event_id += 1
            rid = (data or {}).get("request_id", "") if isinstance(data, dict) else ""
            rid = rid or ACTIVE_REQUEST.get() or self.current_request
            # Credential tools can return secrets. The activity view stores no credential payloads.
            if event == "tool" and any(word in str(text).lower() for word in ("credential", "secret", "token")):
                data = {"phase": (data or {}).get("phase"), "detail": "[credential details hidden]"}
            row = {"id": self.event_id, "event": event, "text": text, "data": data, "at": time.time(), "request_id": rid, "session": self.session}
            if rid and event in {"user", "assistant", "thinking", "model_step", "tool", "helper", "error", "done"}:
                self.store.activity(row)
            self.avatar.event(event, text)
            self.events.append(row)
            for listener in self.listeners:
                if listener.full():
                    while not listener.empty():
                        listener.get_nowait()
                    listener.put_nowait({"id": self.event_id, "event": "resync"})
                else:
                    listener.put_nowait(row)

    def listen(self, cursor=0):
        listener = queue.Queue(maxsize=256)
        with self.lock:
            self.listeners.add(listener)
            recent = [e for e in self.events if e["id"] > cursor]
            if cursor and recent and recent[0]["id"] == cursor + 1 and len(recent) < 256:
                for row in recent:
                    listener.put_nowait(row)
            else:
                listener.put_nowait({"id": self.event_id, "event": "resync"})
        return listener

    def unlisten(self, listener):
        with self.lock:
            self.listeners.discard(listener)

    def snapshot(self):
        with self.lock:
            return {"application": "jaeger-agent", "state_dir": str(self.root), "ready": self.status == "ready", "status": self.status, "error": self.error,
                    "model": self.settings.agent.model or Path(self.settings.agent.model_path).name,
                    "provider": self.settings.agent.provider, "queued": len(self.requests),
                    "voice": self.engine is not None, "session": self.session,
                    "scene": getattr(self.engine, "scene_status", {"waiting": False}),
                    "usage": self.runtime.last_usage if self.runtime else {},
                    "robot_name": self.settings.robot_name, "robot_profile": self.settings.robot_profile}

    def _idle(self):
        if self.dictation.busy:
            raise BusyError("Finish dictation before changing configuration or conversations")
        if self.requests or self.status in {"starting", "working", "switching"}:
            raise BusyError("Stop or finish the active work before changing configuration")
        if self.runtime and self.runtime.helpers and self.runtime.helpers.active:
            raise BusyError("Stop or finish helper tasks before changing configuration")

    def apply(self, values):
        settings = config.Settings.model_validate(values)
        names = [c.name for c in settings.integrations]
        if len(names) != len(set(names)):
            raise ValueError("Integration names must be unique")
        screen = getattr(self, "robot_screen", None)
        with (screen.lock if screen else nullcontext()), self.lock:
            self._idle()
            if settings.app.launch_at_login != self.settings.app.launch_at_login:
                from .login_item import configure
                configure(settings.app.launch_at_login)
            config.save(self.settings_path, settings)
            self.settings = settings
            self.integrations = Integrations(settings.integrations)
            self.avatar.configure(settings.avatar)
            if getattr(self, "robot_screen", None):
                self.robot_screen.sync_avatar(settings.avatar)
            self.emit("settings")
            return self.start()

    def configure_avatar(self, values):
        settings = config.AvatarSettings.model_validate(values)
        screen = getattr(self, "robot_screen", None)
        # Screen settings also enter here: always acquire screen before operator.
        with (screen.lock if screen else nullcontext()), self.lock:
            self.settings = self.settings.model_copy(update={"avatar": settings})
            config.save(self.settings_path, self.settings)
            self.avatar.configure(settings)
            if getattr(self, "robot_screen", None):
                self.robot_screen.sync_avatar(settings)
        return self.avatar.snapshot()

    def configure_chat(self, values):
        """Apply composer edits to current settings, preserving unrelated pages.

        Muting automatic replies is a presentation change: retain the primary
        model, conversation and loaded voice. Other runtime edits use apply().
        """
        if not values or set(values) - {"agent", "voice"}:
            raise ValueError("Expected agent or voice settings")
        with self.lock:
            self._idle()
            data = self.settings.model_dump()
            for section, patch in values.items():
                if not isinstance(patch, dict):
                    raise ValueError("Expected a settings object")
                data[section].update(patch)
            if values.get("voice", {}).get("speak_replies") is True:
                data["voice"]["enabled"] = True
            settings = config.Settings.model_validate(data)
            hot = (set(values) == {"voice"} and set(values["voice"]) == {"speak_replies"}
                   and (self.engine is not None or not settings.voice.speak_replies))
            if hot:
                config.save(self.settings_path, settings)
                self.settings = settings
                if self.engine:
                    self.engine.config = self.engine.config.model_copy(update={
                        "output_mode": settings.voice.output_mode if settings.voice.speak_replies else "text"})
        if not hot:
            self.apply(settings.model_dump())
        self.emit("settings")
        return {"settings": self.settings.model_dump(), "state": self.snapshot(), "restarted": not hot}

    def read_aloud(self, text):
        if self.engine is None:
            raise BusyError("Enable speaking in chat before reading a reply")
        return self.submit(text, kind="read")

    def appearance(self, values):
        appearance = config.Appearance.model_validate(values)
        with self.lock:
            settings = self.settings.model_copy(update={"appearance": appearance})
            config.save(self.settings_path, settings)
            self.settings = settings
        self.emit("appearance", data=appearance.model_dump())
        return appearance.model_dump()

    def start(self):
        with self.lock:
            self._idle()
            self.status, self.error = "starting", None
            self.jobs.put_nowait(("start", "", "", threading.Event()))
        self.emit("state", "starting")
        return {"ok": True, "status": "starting"}

    def submit(self, text, *, kind="turn", session=None, goal_id=""):
        if not isinstance(text, str) or not text.strip() or len(text) > 16000:
            raise ValueError("Send 1–16000 characters")
        with self.lock:
            if session is not None and session != self.session:
                raise BusyError("The conversation changed in another window. Review it before sending.")
            if self.status not in {"ready", "working"}:
                raise BusyError("Choose a model and start the agent first")
            if len(self.requests) >= 16:
                raise BusyError("The task queue is full")
            if goal_id:
                self.store.goal(goal_id)
            rid, cancel = uuid.uuid4().hex, threading.Event()
            self.requests[rid] = cancel
            self.store.task(rid, "operator", text, "queued", session=self.session,
                            goal_id=goal_id, kind="primary" if kind == "turn" else kind)
            self.jobs.put_nowait((kind, rid, text.strip(), cancel))
        self.emit("queue", data={"request_id": rid})
        return {"ok": True, "request_id": rid}

    def work_snapshot(self):
        with self.lock:
            return {"state": self.snapshot(), "tasks": self.store.tasks(), "goals": self.store.goals(),
                    "helpers_enabled": self.settings.agent.helpers_enabled,
                    "helper_limit": self.settings.agent.helper_workers,
                    "helper_active": len(self.runtime.helpers.active) if self.runtime and self.runtime.helpers else 0}

    def save_goal(self, values):
        with self.lock:
            goal_id = values.get("id") or uuid.uuid4().hex
            old = self.store.goal(goal_id) if values.get("id") else {"title": "", "description": "", "status": "planned"}
            status = values.get("status", old["status"])
            active = self.store.tasks(goal_id=goal_id, active=True)
            if status == "completed" and active:
                raise BusyError("Finish or stop this goal's tasks before marking it complete")
            goal = self.store.save_goal(goal_id, values.get("title", old["title"]),
                                        values.get("description", old["description"]), status)
            if status == "paused":
                for task in active:
                    self.cancel_task(task["id"])
        self.emit("work")
        return goal

    def work_on_goal(self, goal_id, instruction="", session=None):
        if not isinstance(instruction, str) or len(instruction) > 4000:
            raise ValueError("Work instructions must be at most 4000 characters")
        with self.lock:
            goal = self.store.goal(goal_id)
            if goal["status"] == "completed":
                raise ValueError("Reopen this goal before assigning more work")
            if self.store.tasks(goal_id=goal_id, active=True):
                raise BusyError("This goal already has work in progress")
            text = (f"Work on this goal: {goal['title']}\n{goal['description']}\n\n"
                    f"Next task: {instruction.strip() or 'Take the next useful step and report the result and remaining work.'}\n"
                    "Save any deliverables under workspace/ using file tools when available. "
                    "Report what you actually completed, output file paths, and any blockers.")
            result = self.submit(text, session=session, goal_id=goal_id)
            self.store.save_goal(goal_id, goal["title"], goal["description"], "active")
        self.emit("work")
        return result

    def cancel_task(self, task_id):
        with self.lock:
            task = self.store.task_by_id(task_id)
            if not task:
                raise ValueError("Task not found")
            if task_id in self.requests:
                self.requests[task_id].set()
                if task_id == self.current_request:
                    if self.runtime:
                        self.runtime.interrupt(session_key=self.session)
                    if self.engine:
                        self.engine.force_listen()
            if self.runtime and self.runtime.helpers:
                self.runtime.helpers.cancel(task_id=task_id)
                for child in self.store.tasks(active=True):
                    if child["parent_task"] == task_id:
                        self.runtime.helpers.cancel(task_id=child["id"])
        self.emit("work")
        return {"ok": True}

    def perform(self, script):
        if self.engine is None:
            raise BusyError('Start voice before performing a scene')
        from ..core.scene import beats
        beats(script)
        return self.submit(script, kind='scene')

    def stop(self):
        with self.lock:
            for cancel in self.requests.values():
                cancel.set()
            if self.runtime:
                self.runtime.interrupt(session_key=self.session)
            if self.engine:
                self.engine.force_listen()
                end_scene = getattr(self.engine, "end_scene", None)
                if end_scene:
                    end_scene()
        self.avatar.stop()
        self.emit("state", "stopping")
        return {"ok": True}

    def reset(self):
        """New chat keeps the old context/history and selects a fresh conversation."""
        with self.lock:
            self._idle()
            session = "chat-" + uuid.uuid4().hex
            self.store.add_conversation(session)
            return self.select_conversation(session)

    def activity(self):
        return [e for e in self.store.activity() if e.get("session", "robot") == self.session]

    def conversation(self):
        with self.lock:
            return {"state": self.snapshot(), "history": self.store.history(self.session),
                    "activity": self.activity(), "conversations": self.store.conversations()}

    def dictate(self, on):
        """The composer's microphone: start recording, or stop and return the words. Not while voice mode is listening."""
        if on:
            if self.microphone is not None or (self.settings.voice.enabled and self.settings.voice.microphone_enabled):
                raise ValueError("Voice mode is already listening. Turn it off to dictate.")
            self.dictation.start(self.settings.voice.input_device)
            return {"recording": True}
        return {"recording": False, "text": self.dictation.stop(getattr(self.engine, "node_stt", None), self.settings.voice.hearing)}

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

    def _credentials(self):
        from ..core.credentials import get_credential
        from ..core.runtime import _DEFAULT_KEY_ENV
        names = {self.settings.agent.api_key_env or _DEFAULT_KEY_ENV.get(self.settings.agent.provider, "")} | {c.token_env for c in self.settings.integrations}
        for name in names - {""}:
            if (self.layout.credentials_dir / name).is_file():
                os.environ[name] = get_credential(self.layout, name)

    def credential(self, name, value):
        from ..core.credentials import set_credential
        if not name or not name.replace("_", "a").isalnum() or name[0].isdigit():
            raise ValueError("Use an environment variable name")
        set_credential(self.layout, name, value)
        os.environ[name] = value
        return {"ok": True, "name": name, "configured": True}

    def _start_runtime(self):
        self._shutdown_runtime()
        self._credentials()
        if self.runtime_factory is None:
            from ..core.runtime import DefaultAgentRuntime
            factory = DefaultAgentRuntime
        else:
            factory = self.runtime_factory
        self.runtime = factory(config=self.settings.agent.model_dump())
        self.runtime.extra_tools = self.integrations.tools()
        service = self
        class Events:
            def activity(self, kind, text, **_):
                service.emit(kind, text)
            def tool(self, name, phase, **kwargs):
                service.emit("tool", name, {"phase": phase, **kwargs})
            def tool_result(self, name, **kwargs):
                service.emit("tool", name, {"phase": "result", **kwargs})
        self.runtime.start(events=Events())
        if self.runtime.helpers:
            self.runtime.helpers.emit = lambda kind, data: self.emit(kind, data=data)
        if self.settings.voice.enabled:
            if threading.current_thread() is not threading.main_thread():
                raise RuntimeError("Voice must run on the owning process's main thread; use python -m jaeger_agent.ui")
            from ..core.engine import GemmaMultimodal
            from ..core.config import MultimodalConfig
            from ..core.audio import Speaker
            v = self.settings.voice
            def event(e):
                if e.kind == "audio":
                    return  # audio plays on this robot; never duplicate it in the operator browser
                if e.kind in {"mic", "voiced"}:
                    return
                if e.kind == "user":
                    if ACTIVE_REQUEST.get():
                        return  # typed requests are already recorded by the queue
                    if not self.current_request:
                        self.current_request = "voice-" + uuid.uuid4().hex
                    self.status = "working"
                elif e.kind == "turn":
                    self.status = "ready"
                    if self.current_request.startswith("voice-"):
                        self.emit("done")
                        self.current_request = ""
                self.emit(e.kind, e.text, e.data)
            mode = v.output_mode if v.speak_replies else "text"
            defaults = MultimodalConfig()
            from ..core import context
            context.STRUCTURED_CONTEXT = v.structured_context
            self.engine = GemmaMultimodal(runtime=self.runtime, on_event=event, want_vision=v.vision_enabled,
                config=MultimodalConfig(output_mode=mode, wake_required=v.wake_required,
                    audio_mode=v.audio_mode, kokoro_language=v.kokoro_language,
                    silero_model_path=v.silero_model_path or defaults.silero_model_path,
                    vision_mmproj_path=v.vision_mmproj_path or defaults.vision_mmproj_path,
                    session_key=self.session, stt_model=v.hearing, kokoro_voice=v.voice,
                    input_device=v.input_device, output_device=v.output_device),
                output_mode=mode, outputs=[Speaker(v.output_device), self.avatar])
            self.engine.load()
            self.engine.set_barge_mode(v.barge_mode)
            if v.microphone_enabled:
                self._open_microphone(v.input_device)
        else:
            # Served models don't generate or spend tokens during warmup.
            self.runtime.warmup(session_key=self.session)
        self.status, self.error = "ready", None
        self.emit("state", "ready")

    def _work(self):
        while True:
            try:
                job = self.jobs.get(timeout=1)
            except queue.Empty:
                from .schedules import tick
                try:
                    tick(self)
                except Exception as exc:
                    self.emit("schedule_error", str(exc))
                continue
            if job is None:
                break
            kind, rid, text, cancel = job
            token = ACTIVE_REQUEST.set(rid)
            task_token = TASK_CONTEXT.set(self.store.task_by_id(rid))
            self.current_request = rid
            try:
                if kind == "start":
                    self._start_runtime()
                elif cancel.is_set():
                    self.store.task(rid, "operator", text, "interrupted", "Cancelled before execution")
                elif kind == "switch":
                    self._switch_conversation(text)
                elif kind == "delete":
                    self._delete_conversation(text)
                elif kind == "read":
                    self.status = "working"
                    self.store.task(rid, "operator", text, "running")
                    with turn_cancellation(cancel):
                        self.engine.read_aloud(text)
                    self.store.task(rid, "operator", text, "interrupted" if cancel.is_set() else "completed")
                else:
                    self.status = "working"
                    self.store.task(rid, "operator", text, "running")
                    self.emit("user", text, {"request_id": rid})
                    with turn_cancellation(cancel):
                        if self.engine:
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
                            result = self.runtime.run_turn(text, session_key=self.session,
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
                    if kind in {"turn", "scheduled", "scene", "cue", "read", "switch", "delete"} and self.runtime:
                        self.status = "working" if self.requests else "ready"
                self.emit("conversation" if kind in {"switch", "delete"} else "done", data={"request_id": rid})
                self.current_request = ""
                ACTIVE_REQUEST.reset(token)
                TASK_CONTEXT.reset(task_token)
        self._shutdown_runtime()

    def _close_microphone(self):
        self.audio_stop.set()
        if self.microphone:
            self.microphone.stop()
            self.microphone.close()
            self.microphone = None
        if self.engine:
            self.engine.force_listen()
        if self.audio_thread:
            self.audio_thread.join(timeout=3)
            self.audio_thread = None

    def _shutdown_runtime(self):
        self._close_microphone()
        if self.engine:
            self.engine.close()
        elif self.runtime:
            self.runtime.close()
        self.engine = self.runtime = None

    def _open_microphone(self, device):
        import sounddevice
        frames = queue.Queue(maxsize=32)
        self.audio_stop.clear()
        engine = self.engine
        def capture(audio, *_):
            if engine.half_duplex and engine.speaking.is_set():
                return
            try:
                frames.put_nowait(audio[:, 0].copy())
            except queue.Full:
                pass
        def listen():
            while not self.audio_stop.is_set():
                try:
                    frame = frames.get(timeout=.1)
                except queue.Empty:
                    continue
                engine.push_audio(frame)
        self.microphone = sounddevice.InputStream(samplerate=16000, channels=1,
            blocksize=engine.FRAME, device=device, callback=capture)
        self.microphone.start()
        self.audio_thread = threading.Thread(target=listen, daemon=True, name="jaeger-microphone")
        self.audio_thread.start()

    def run(self):
        """Own the main thread so platform speech engines load and close safely."""
        if self.worker:
            raise RuntimeError("Operator already has a worker")
        self._work()

    def tools(self):
        from jaeger_os.core.tools.tool_registry import get_tools
        tools = list(get_tools()) + self.integrations.tools()
        if self.runtime and self.runtime.helpers:
            parent = self.runtime._sessions.get(self.session)
            if parent is not None:
                tools += self.runtime.helpers.tools(self.session, parent)
        disabled = set(self.settings.agent.disabled_tools)
        return [{"name": t.name, "description": t.description, "category": t.toolset or "general",
                 "side_effect": t.side_effect or "unclassified", "permission": t.permission_tier,
                 "available": t.is_available(), "enabled": t.name not in disabled and self.settings.agent.tools_enabled}
                for t in sorted(tools, key=lambda t: t.name)]

    def skills(self):
        from ..skill_registry.playbook_skills import discover_playbooks
        return [{"name": s.name, "description": s.description, "category": s.category,
                 "origin": s.origin, "path": str(s.path)} for s in discover_playbooks()]

    def save_skill(self, name, content):
        import re
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name) or not isinstance(content, str) or not 1 <= len(content) <= 50000:
            raise ValueError("Use a short skill name and 1–50000 characters of Markdown")
        folder = self.layout.skills_dir / name
        if folder.is_symlink():
            raise ValueError("Cannot overwrite a linked skill")
        folder.mkdir(exist_ok=True)
        target = folder / "SKILL.md"
        if target.is_symlink():
            raise ValueError("Cannot overwrite a linked skill")
        target.write_text(content)
        (folder / ".origin").write_text("user")
        return {"ok": True}

    def models(self, remote=False):
        models = []
        from ..core.policy import LLMS
        seen = set()
        for choice in LLMS.values():
            if choice.present and str(choice.path) not in seen:
                models.append({"id": choice.path.stem, "path": str(choice.path), "source": "local"})
                seen.add(str(choice.path))
        for path in sorted((Path.home() / ".cache/jaeger/models").glob("*.gguf")):
            if str(path) not in seen:
                models.append({"id": path.stem, "path": str(path), "source": "local"})
        if remote:
            import requests
            from ..core.runtime import _DEFAULT_KEY_ENV
            cfg = self.settings.agent
            base = cfg.base_url or {"ollama": "http://127.0.0.1:11434/v1", "lmstudio": "http://127.0.0.1:1234/v1",
                                   "openai": "https://api.openai.com/v1"}.get(cfg.provider)
            if not base:
                raise ValueError("Set an OpenAI-compatible endpoint to discover its models")
            key = os.environ.get(cfg.api_key_env or _DEFAULT_KEY_ENV.get(cfg.provider, ""), "")
            response = requests.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=8)
            response.raise_for_status()
            models += [{"id": m["id"], "source": "provider"} for m in response.json().get("data", [])]
        return models

    def device(self):
        import platform
        modules = []
        for name in ("jaeger-agent", "jaeger-os", "jaeger-kokoro-tts", "jaeger-whisper-stt", "jaeger-animation"):
            try:
                version = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                version = None
            modules.append({"name": name, "version": version, "installed": version is not None})
        result = {"hostname": platform.node(), "platform": platform.platform(), "machine": platform.machine(),
                  "disk_free_gb": round(shutil.disk_usage(self.root).free / 1024**3, 1), "modules": modules,
                  "capabilities": self.device_source(), "state_dir": str(self.root), "audio_devices": []}
        from .telemetry import sample
        result.update(sample())
        try:
            import sounddevice
            result["audio_devices"] = [{"id": i, "name": d["name"], "inputs": d["max_input_channels"],
                                        "outputs": d["max_output_channels"]} for i, d in enumerate(sounddevice.query_devices())]
        except Exception:
            pass
        return result

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.dictation.cancel()
        self.stop()
        self.jobs.put(None)
        if self.worker:
            self.worker.join(timeout=10)
        else:
            self._shutdown_runtime()
        if getattr(self, "robot_screen", None):
            self.robot_screen.players.close_all()
        self.avatar.close()
        if not self.worker or not self.worker.is_alive():
            self.store.close()
