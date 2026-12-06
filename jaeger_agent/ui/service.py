"""Operator composition root and observable state around one AgentRuntime.

Queueing, runtime lifecycle, configuration, conversations, work records and
catalog queries have separate modules. The public Operator API is unchanged.
"""
from __future__ import annotations
from collections import deque
from pathlib import Path
import os
import queue
import threading
import time
from ..core.integrations import Integrations
from ..core.runtime_store import RuntimeStore
from ..core.workspace import DefaultWorkspace, bind
from . import settings as config
from .operator_state import ACTIVE_REQUEST as ACTIVE_REQUEST, BusyError as BusyError
from . import operator_jobs, operator_runtime, operator_conversations, operator_config, operator_catalog, operator_work, operator_chat

class Operator:
    def __init__(self, root: Path, *, runtime_factory=None, devices=None, background=True):
        self.root = root.expanduser().resolve()
        from .instance_backups import restore_on_start
        restored = restore_on_start(self.root)
        self.layout = DefaultWorkspace(self.root).create()
        self.layout.credentials_dir = self.root / "credentials"
        bind(self.layout)
        self.settings_path = self.root / "operator.json"
        self.settings = config.load(self.settings_path)
        if self.settings.avatar_default is not None:
            self.settings.avatar = self.settings.avatar_default.model_copy(deep=True)
        self.store = RuntimeStore(self.layout.memory_dir / "runtime.sqlite3")
        self.store.recover_tasks()
        self.integrations = Integrations(self.settings.integrations)
        from .model_manager import ModelManager
        self.model_manager = ModelManager(self.root)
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
        self.phase = ""
        if not self.store.conversations():
            self.store.add_conversation("robot")
        self.session = self.store.active_conversation()
        if self.session not in {c["id"] for c in self.store.conversations()}:
            self.session = self.store.active_conversation(self.store.conversations()[0]["id"])
        self.lock = threading.RLock()
        from .work_board import WorkBoard
        from .work_cadence import GoalCadence
        self.work_board = WorkBoard(self)
        self.cadence = GoalCadence(self)
        if restored:
            self.cadence.store.configure({"enabled": False, "dispatch_ready": False})
        from .deepthink import DeepThink
        self.deepthink = DeepThink(self)
        self.events = deque(maxlen=1000)
        from ..core.timeline import Feed, frame
        # The realtime contract's two streams. They belong to the service, so a reader stays connected while the
        # voice engine is started again.
        self.realtime = Feed(b": keepalive\n\n")
        self.tap = Feed(frame({"type": "keepalive"}))
        self.clips: dict[str, dict] = {}      # ready sound waiting for its turn to be played (operator_jobs.play)
        self.progress = ""                    # the last thing start-up said it was doing
        self.event_id = 0
        self.listeners = set()
        self.jobs = queue.Queue(maxsize=16)
        self.requests: dict[str, threading.Event] = {}
        self.chat_steers: set[str] = set()
        self.closed = False
        from .work_index import WorkIndex
        from .work_metrics import WorkMetrics
        from .work_dispatch import WorkDispatcher
        self.work_index = WorkIndex(self)
        self.work_metrics = WorkMetrics(self)
        self.dispatcher = WorkDispatcher(self)
        from .approvals import Approvals
        self.approvals = Approvals(self)
        from .channel_service import Channels
        self.channels = Channels(self)
        self.worker = None
        if background:
            self.worker = threading.Thread(target=self._work, name="jaeger-primary", daemon=True)
            self.worker.start()


    def emit(self, event, text="", data=None):
        with self.lock:
            if event == 'approval':
                self.work_metrics.sample()
            if event == 'status':
                self.progress = str(text)
            if event == 'state' and text in {'thinking', 'speaking', 'listening'}:
                self.phase = text
            elif event == 'user':
                self.phase = 'thinking'
            elif event == 'done':
                self.phase = ''
            self.event_id += 1
            rid = (data or {}).get("request_id", "") if isinstance(data, dict) else ""
            rid = rid or ACTIVE_REQUEST.get() or self.current_request
            # Credential tools can return secrets. The activity view stores no credential payloads.
            if event == "tool" and any(word in str(text).lower() for word in ("credential", "secret", "token")):
                data = {**{k: v for k, v in (data or {}).items() if k in {"phase", "call_id", "elapsed_s", "ok", "helper_id", "session"}},
                        "detail": "[credential details hidden]"}
            from ..core.runtime_store import TASK_CONTEXT
            task_session = (TASK_CONTEXT.get() or {}).get("session")
            default_session = task_session or self.deepthink.session or self.session
            session = data.get("session", default_session) if isinstance(data, dict) else default_session
            row = {"id": self.event_id, "event": event, "text": text, "data": data, "at": time.time(), "request_id": rid, "session": session}
            if rid and event in {"user", "assistant", "thinking", "model_step", "tool", "helper", "steer", "error", "done"}:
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
        from .avatar_selection import display_name
        with self.lock:
            return {"application": "jaeger-agent", "state_dir": str(self.root),
                    "app_name": self.settings.app.app_name.strip() or os.environ.get("JAEGER_APP_TITLE") or "Jaeger Agent", "ready": self.status == "ready", "status": self.status, "error": self.error,
                    "model": self.settings.agent.model or Path(self.settings.agent.model_path).name,
                    "provider": self.settings.agent.provider, "queued": len(self.requests),
                    "voice": self.engine is not None, "session": self.session,
                    "current_request": self.current_request, "chat_queue": operator_chat.queue_snapshot(self), "phase": self.phase,
                    "scene": getattr(self.engine, "scene_status", {"waiting": False}),
                    "usage": self.runtime.last_usage if self.runtime else {},
                    "robot_name": display_name(self.settings), "robot_profile": self.settings.robot_profile}


    def _idle(self):
        if getattr(self, "maintenance", False):
            raise BusyError("An application update or restart is in progress")
        if self.dictation.busy:
            raise BusyError("Finish dictation before changing configuration or conversations")
        if self.requests or self.status in {"starting", "working", "switching"}:
            raise BusyError("Stop or finish the active work before changing configuration")
        if self.runtime and self.runtime.helpers and self.runtime.helpers.active:
            raise BusyError("Stop or finish helper tasks before changing configuration")


    def apply(self, values):
        return operator_config.apply(self, values)


    def configure_avatar(self, values):
        return operator_config.configure_avatar(self, values)


    def configure_chat(self, values):
        return operator_config.configure_chat(self, values)


    def read_aloud(self, text):
        return operator_config.read_aloud(self, text)


    def appearance(self, values):
        return operator_config.appearance(self, values)


    def start(self):
        return operator_jobs.start(self)


    def submit(self, text, *, kind='turn', session=None, goal_id='', work_id='', work_source=''):
        return operator_jobs.submit(self, text, kind=kind, session=session, goal_id=goal_id,
                                    work_id=work_id, work_source=work_source)

    def steer_chat(self, values):
        return operator_chat.steer(self, values)

    def update_chat_queue(self, values):
        return operator_chat.update(self, values)


    def work_snapshot(self):
        return operator_work.work_snapshot(self)


    def save_goal(self, values):
        return operator_work.save_goal(self, values)


    def work_on_goal(self, goal_id, instruction='', session=None):
        return operator_work.work_on_goal(self, goal_id, instruction, session)


    def cancel_task(self, task_id):
        return operator_work.cancel_task(self, task_id)


    def perform(self, script):
        return operator_jobs.perform(self, script)


    def play(self, **clip):
        return operator_jobs.play(self, **clip)


    def stop(self):
        return operator_jobs.stop(self)


    def reset(self):
        return operator_conversations.reset(self)


    def activity(self):
        return operator_conversations.activity(self)


    def conversation(self):
        return operator_conversations.conversation(self)


    def dictate(self, on):
        """The composer's microphone: start recording, or stop and return the words. Not while voice mode is listening."""
        if on:
            if self.microphone is not None or (self.settings.voice.enabled and self.settings.voice.microphone_enabled):
                raise ValueError("Voice mode is already listening. Turn it off to dictate.")
            self.dictation.start(self.settings.voice.input_device)
            return {"recording": True}
        return {"recording": False, "text": self.dictation.stop(getattr(self.engine, "node_stt", None), self.settings.voice.hearing)}


    def update_conversation(self, values):
        return operator_conversations.update_conversation(self, values)


    def delete_conversation(self, session):
        return operator_conversations.delete_conversation(self, session)


    def _delete_conversation(self, session):
        return operator_conversations._delete_conversation(self, session)


    def select_conversation(self, session):
        return operator_conversations.select_conversation(self, session)


    def _switch_conversation(self, session):
        return operator_conversations._switch_conversation(self, session)


    def _credentials(self):
        return operator_config._credentials(self)


    def credential(self, name, value):
        return operator_config.credential(self, name, value)


    def _start_runtime(self, **options):
        return operator_runtime._start_runtime(self, **options)


    def _work(self):
        return operator_jobs._work(self)


    def _close_microphone(self):
        return operator_runtime._close_microphone(self)


    def _shutdown_runtime(self):
        return operator_runtime._shutdown_runtime(self)


    def _open_microphone(self, device):
        return operator_runtime._open_microphone(self, device)


    def run(self):
        return operator_runtime.run(self)


    def tools(self):
        return operator_catalog.tools(self)


    def skills(self):
        return operator_catalog.skills(self)


    def save_skill(self, name, content):
        return operator_catalog.save_skill(self, name, content)


    def models(self, remote=False):
        return operator_catalog.models(self, remote)


    def device(self):
        return operator_catalog.device(self)


    def close(self):
        return operator_runtime.close(self)
