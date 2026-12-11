"""Runtime operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
import queue
import threading
import uuid
from .operator_state import ACTIVE_REQUEST

def _start_runtime(self, *, model_override=None, with_voice=True):
    self._shutdown_runtime()
    self._credentials()
    if self.runtime_factory is None:
        from ..core.runtime import DefaultAgentRuntime
        factory = DefaultAgentRuntime
    else:
        factory = self.runtime_factory
    from .avatar_selection import runtime_settings, display_name
    agent_settings, voice_settings = runtime_settings(self.settings)
    if model_override:
        agent_settings = agent_settings.model_copy(update=model_override)
    self.runtime = factory(config=agent_settings.model_dump())
    self.runtime.extra_tools = self.integrations.tools()
    from .agent_identity import set_name
    self.runtime.host_services = {"integrations": lambda: self.integrations,
                                  "set_name": lambda name: set_name(self, name),
                                  "work_overview": self.work_index.overview,
                                  "session_tools": self.channels.filter_tools,
                                  "identity_name": lambda: display_name(self.settings)}
    from .permissions import tool_policy
    self.runtime.permission_policy = tool_policy(self.settings.agent, self.approvals)
    service = self
    class Events:
        def tool_record(self, name, record):
            service.emit("tool", name, record)
        def activity(self, kind, text, **_):
            service.emit(kind, text)
        def tool(self, name, phase, **kwargs):
            service.emit("tool", name, {"phase": phase, **kwargs})
        def tool_result(self, name, **kwargs):
            service.emit("tool", name, {"phase": "result", **kwargs})
    self.runtime.start(events=Events())
    if self.runtime.helpers:
        self.runtime.helpers.emit = lambda kind, data: self.emit(kind, data.get("name", ""), data=data)
    if self.settings.voice.enabled and with_voice:
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("Voice must run on the owning process's main thread; use python -m jaeger_agent.ui")
        from ..core.engine import GemmaMultimodal
        from ..core.config import MultimodalConfig
        from ..core.audio import Silent, Speaker
        import json
        v = voice_settings
        def event(e):
            if e.kind == "realtime":     # its own stream (GET /api/realtime/events); the pages' /events is as it was
                return self.realtime.write(f"data: {json.dumps({'type': e.text, **e.data}, default=str)}\n\n".encode())
            if e.kind == "audio":
                return  # audio plays on this robot; never duplicate it in the operator browser
            if e.kind in {"mic", "voiced"}:
                return
            if e.kind == "user":
                if ACTIVE_REQUEST.get():
                    return  # typed requests are already recorded by the queue
                if not self.current_request:
                    self.current_request = "voice-" + uuid.uuid4().hex
                self.store.task(self.current_request, 'operator', e.text, 'running', kind='voice', session=self.session)
                self.status = "working"
                self.work_metrics.sample()
            elif e.kind == "turn":
                self.status = "ready"
                if self.current_request.startswith("voice-"):
                    latest = self.store.history(self.session, 1)
                    result = latest[-1] if latest else {}
                    task = self.store.task_by_id(self.current_request)
                    if not task or result.get('created', 0) < task['created']:
                        result = {'outcome': 'interrupted', 'answer': 'No completed voice turn recorded'}
                    self.store.task(self.current_request, 'operator', '', result.get('outcome', 'interrupted'), result.get('answer', ''))
                    self.store.link_voice_turn(self.session, self.current_request)
                    self.emit("done")
                    self.current_request = ""
                self.work_metrics.sample()
            self.emit(e.kind, e.text, e.data)
        mode = v.output_mode if v.speak_replies else "text"
        defaults = MultimodalConfig()
        from ..core import context
        context.STRUCTURED_CONTEXT = v.structured_context
        engine_factory = getattr(self.runtime, "create_multimodal_engine", GemmaMultimodal)
        self.engine = engine_factory(runtime=self.runtime, on_event=event, want_vision=v.vision_enabled,
            config=MultimodalConfig(output_mode=mode, wake_required=v.wake_required,
                audio_mode=v.audio_mode if v.output == "device" else "structured", kokoro_language=v.kokoro_language,
                silero_model_path=v.silero_model_path or defaults.silero_model_path,
                vision_mmproj_path=v.vision_mmproj_path or defaults.vision_mmproj_path,
                session_key=self.session, stt_model=v.hearing, kokoro_voice=v.voice,
                input_device=v.input_device, output_device=v.output_device,
                output_latency_ms=v.output_latency_ms, expression_cues=v.expression_cues),
            output_mode=mode, play=v.output == "device",
            outputs=[Speaker(v.output_device) if v.output == "device" else Silent(), self.avatar])
        self.engine.timeline.tap = self.tap
        self.engine.expression_offers = lambda: self.avatar.tools()["offers"]   # the cue prompt names this look's moves
        if callable(getattr(self.engine, "configure_duplex", None)):
            self.engine.configure_duplex(v.duplex.model_dump())
        self.engine.load()
        self.engine.set_barge_mode(v.barge_mode)
        if v.microphone_enabled:
            # Off the startup path: macOS can hold the first open behind its permission prompt, and the
            # app must be usable (typing, settings) meanwhile.
            # ponytail: no lock against a shutdown during that prompt; add one if restarts ever race it.
            def listen(engine=self.engine):
                try:
                    if self.engine is engine: self._open_microphone(v.input_device)
                except Exception as error:
                    self.emit("status", f"Microphone unavailable: {error}")
            threading.Thread(target=listen, daemon=True, name="open-microphone").start()
        elif callable(getattr(self.engine, "open_microphone", None)):
            # quasi/full: the duplex device is open to speak; with the microphone off it must not hear.
            mic = self.engine.open_microphone(v.input_device)
            if mic is not None:
                mic.stop()
    else:
        # Served models don't generate or spend tokens during warmup.
        self.runtime.warmup(session_key=self.session)
    self.status, self.error = "ready", None
    self.work_metrics.sample()
    self.emit("state", "ready")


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
    self.work_metrics.sample()


def _open_microphone(self, device):
    open_capture = getattr(self.engine, "open_microphone", None)
    # The engine's own duplex device (quasi/full) already has the microphone: one open, not two.
    mic = open_capture(device) if callable(open_capture) else None
    if mic is not None:
        self.microphone = mic
        return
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


def close(self):
    if self.closed:
        return
    self.closed = True
    self.channels.close()
    self.work_metrics.close()
    self.model_manager.close()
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
        self.cadence.store.close()
        self.store.close()
        self.channels.close_store()
