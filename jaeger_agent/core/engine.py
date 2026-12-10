"""Headless core multimodal orchestrator backed by an injected AgentRuntime.

The audio, turn-taking, and vision transport are the verified VoiceLLM
framework.  The brain substitution is intentional: JaegerAgent's runtime owns
tools, skills, prompts, and conversation memory.  The optional ``llm-gemma``
node remains available only as the playground's non-agentic baseline.

Implementation is separated into core.multimodal collaborators. This facade
keeps the existing constructor and public host contract.
"""
from __future__ import annotations
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Mapping
import numpy as np
from .audio import Speaker
from .config import MultimodalConfig
from .contracts import AgentRuntime
from .node import resolve_runtime_factory
from .context import (
    TurnAnnotator,
)
from .events import Event
from .timeline import Timeline
from .outputs import (
    OutputMode, multimodal_output_scope,
)
from .policy import (
    EARLY_DECODE_MS,
    FRAME_MS,
    MIN_SPEECH_MS,
    PRE_ROLL_MS,
    SAMPLE_RATE,
    SILENCE_HANGOVER_MS,
    SILERO_CLOSE_P,
    SILERO_OPEN_P,
    SileroVad,
)
from .runtime_brain import AgentRuntimeBrain as AgentRuntimeBrain
from .multimodal import hearing, conversation, speech_output, scene_player, lifecycle, duplex
from .multimodal.nodes import dxr as dxr, strm as strm, stt_mod as stt_mod, vis_mod as vis_mod, llm_mod as llm_mod, tts_mod as tts_mod, AudioIO as AudioIO, BargeMonitor as BargeMonitor, _agc_gain as _agc_gain, DriftAnchor as DriftAnchor, IncrementalTranscriber as IncrementalTranscriber, StreamAnnotator as StreamAnnotator, StreamGovernor as StreamGovernor, UtteranceAggregator as UtteranceAggregator, sentence_turn as sentence_turn
from .multimodal.conversation import SCENE_GRACE_S as SCENE_GRACE_S

class GemmaMultimodal:
    """The engine. Feed it audio, text and images; it emits Events.

    It owns no thread and no window. `push_audio` is called with whatever
    frames the caller has — a microphone callback, a WAV replay, a Qt worker —
    and every decision comes back through `on_event`. The only blocking call
    is playback, which is intrinsic to half duplex: the mic is closed for
    exactly as long as the speaker is busy.
    """


    FRAME = SAMPLE_RATE * FRAME_MS // 1000


    SELF_ECHO_GRACE_S = 2.5


    MAX_TOKENS = 160


    def __init__(
        self,
        on_event=None,
        want_vision: bool = False,
        extra_prompt: str = "",
        play: bool = True,
        half_duplex: bool = True,
        audio_mode: str | None = None,
        output_mode: OutputMode | None = None,
        *,
        runtime: AgentRuntime | None = None,
        runtime_factory: str | Any | None = None,
        runtime_config: Mapping[str, Any] | None = None,
        config: MultimodalConfig | Mapping[str, Any] | None = None,
        use_offline_fallback: bool = False,
        outputs: Any = None,
        listens_while_thinking: bool = False,
    ) -> None:
        output_was_explicit = output_mode is not None
        if isinstance(config, Mapping):
            output_was_explicit = output_was_explicit or "output_mode" in config
        elif isinstance(config, MultimodalConfig):
            output_was_explicit = output_was_explicit or (
                "output_mode" in config.model_fields_set
            )
        self.config = (
            config
            if isinstance(config, MultimodalConfig)
            else MultimodalConfig.model_validate(config or {})
        )
        if output_mode is not None:
            if output_mode not in {"dynamic", "speech", "text", "mirror"}:
                raise ValueError("output_mode must be dynamic|speech|text|mirror")
            self.config = self.config.model_copy(update={"output_mode": output_mode})
        chatbot_requested = bool(
            runtime_config is not None
            and runtime_config.get("tools_enabled") is False
        )
        if not output_was_explicit and (use_offline_fallback or chatbot_requested):
            # Both lanes intentionally reproduce the imported Gemma baseline.
            # They cannot select an output tool, so dynamic would silently
            # turn the historical spoken assistant into a text-only one.
            self.config = self.config.model_copy(update={"output_mode": "speech"})
        audio_mode = audio_mode or self.config.audio_mode
        self.on_event = on_event or (lambda ev: None)
        # The same conversation as ``realtime`` events on one clock, for whoever follows it (core/timeline.py).
        self.timeline = Timeline(
            lambda kind, data: self.on_event(Event("realtime", kind, data)),
            lambda: {"mode": self.audio_mode, "voice": getattr(self.node_tts, "voice", "")},
            self.config.output_latency_ms)
        # Half is the DEFAULT and the name of the file, because it is the mode
        # that needs no echo canceller. Setting this False leaves the mic open
        # so you can interrupt, and leans on the self-echo guard below — which
        # catches the runaway loop but not a voice talking OVER the agent.
        self.half_duplex = half_duplex
        # A heard turn has a thread of its own, and the mic goes on hearing
        # while she thinks: always with an open mic; with a closed one only
        # when the caller asks, because it must then bring the sound in real
        # time (a file replayed at full speed would run ahead of the answer).
        # The mic is still closed while she SPEAKS: that is what half duplex
        # is for. Hearing while she thinks is what lets a person who was only
        # pausing go on (see _picked_up).
        self._apart = not half_duplex or listens_while_thinking
        self.want_vision = want_vision
        self.extra_prompt = extra_prompt.strip()
        # How she talks right now, as short rules. Said with each turn, not in the
        # system prompt: a small model follows it there, and changing it reads
        # nothing again (tests/test_manner.py).
        self.manner = ""
        self.play = play
        # Where the voice goes (see core/audio.py). The app's list wins; with
        # none given it is this machine's speaker. The echo-cancelling modes
        # play through their own duplex device, so they get no default.
        self._outputs_defaulted = outputs is None   # a duplex mode that falls back gets the speaker back
        if outputs is None:
            outputs = ([Speaker(self.config.output_device)]
                       if play and audio_mode in ("plain", "structured") else [])
        self.outputs = list(outputs)
        self.llm = self.tts = self.stt = None
        # the agent is COMPOSED of nodes — each capability its own folder
        self.node_stt = stt_mod.build()
        self.node_vision = vis_mod.build()
        if runtime is not None and use_offline_fallback:
            raise ValueError("runtime and use_offline_fallback are mutually exclusive")
        if use_offline_fallback:
            self.node_llm = llm_mod.build()
        else:
            if runtime is None:
                factory = resolve_runtime_factory(
                    runtime_factory or "jaeger_agent.core.runtime:create_runtime"
                )
                agent_config = dict(runtime_config or {})
                provider = str(agent_config.get("provider") or "llama_cpp").lower()
                if provider in {"llama_cpp", "llama-cpp", "local", "local-llama"}:
                    agent_config.setdefault(
                        "model_path", self.config.fallback_llm_model_path
                    )
                runtime = factory(config=agent_config)
            self.node_llm = AgentRuntimeBrain(runtime, self.config.session_key)
        self.node_tts = tts_mod.build()
        self.vision_ready = False

        self._vad = None
        self._frames: list[np.ndarray] = []
        self._pre: deque = deque(maxlen=PRE_ROLL_MS // FRAME_MS)   # the sound just before a phrase opens
        self._in_speech = False
        self._voiced = self._silent = 0
        self._started = 0.0
        self._hang = max(1, SILENCE_HANGOVER_MS // FRAME_MS)
        self._open_p, self._close_p = SILERO_OPEN_P, SILERO_CLOSE_P   # speech opens / stays open at this probability
        self._minb = max(1, MIN_SPEECH_MS // FRAME_MS)
        # Hearing starts this many quiet frames in — before the endpoint — and
        # its answer is used only if the quiet holds (see EARLY_DECODE_MS).
        self._early_at = EARLY_DECODE_MS // FRAME_MS
        self._early = None            # (pending words, "nobody needs this" flag)
        self._speculative = True      # the early pass is on (Settings: early transcription)
        # Once the early pass reads as a finished sentence, this much quiet ends the turn (Settings: early_end_ms).
        self._early_end_at = max(1, duplex.DEFAULTS["early_end_ms"] // FRAME_MS)
        self._decoder = ThreadPoolExecutor(1, thread_name_prefix="hearing")

        self.speaking = threading.Event()
        self._pending_image: str | None = None
        self._last_spoken = ""
        self._last_spoken_at = 0.0
        self._followup_deadline = 0.0
        self._turns = 0
        self._closing = False
        self._paused = threading.Event()
        self._force_listen_evt = threading.Event()
        self._index = 0
        self._residue = np.zeros(0, dtype=np.float32)
        #: caller-registered: empty the input queue feeding push_audio.
        #: The original MicStream drains ITS queue on pause and on resume;
        #: this engine does not own the queue, so the owner hands us the drain.
        self.drain_input = lambda: None
        # ── audio pipeline: one of the four verified input modes ──
        assert audio_mode in ("plain", "structured", "quasi", "full"), audio_mode
        self.audio_mode = audio_mode
        self.annotator = TurnAnnotator() if audio_mode != "plain" else None
        self._prev_end = {"t": None}
        self._hold = {"text": "", "deadline": 0.0, "turns": []}
        self._agc = {"peak": 0.0, "noise": 0.02}
        self._io = None
        self._mic_muted = threading.Event()   # the app closed its microphone; the duplex device stays open to speak
        self._barge_tail: list = []           # what they said over her when she stopped, heard next
        # How a voice over hers is judged (Settings > continuous listening; see configure_duplex).
        self._duplex = dict(duplex.DEFAULTS)
        self._duplex_stats = {"packets": 0, "interruptions": 0, "echo_cuts_blocked": 0,
                              "ducks": 0, "backchannels": 0, "early_ends": 0}
        self._echo_ref = np.zeros(0, dtype=np.float32)   # her recent sound, for the echo guard
        self._barge_vad = None                # a detector of its own: the speak watcher's thread is not the ear's
        self._ear_stop = threading.Event()
        self._ear_thread = None
        self._preview_stop = threading.Event()
        self._preview_thread = None
        self._seng = self._sgov = self._sanchor = self._sann = None
        self._agg = UtteranceAggregator() if audio_mode == "full" else None
        self._label_q: list = []
        # one brain: typed, spoken, and held turns all respond through this
        # lock, so a typed message during duplex speech serializes instead
        # of racing the LLM
        self._respond_lock = threading.Lock()
        # One turn has the floor, from its words to its end. With an open mic
        # (half_duplex=False) turns come from more than one thread; this is
        # what keeps their events, the voice and the session apart.
        self._floor = threading.Lock()
        self._staged = None               # a scene a tool staged in this turn
        self._scene = None                # a two-sided scene's remaining lines, while it waits for the other person
        self._scene_expect = ""           # the line they are expected to say
        self._scene_from = 0.0            # when her own part will have been played (time.monotonic)
        self._sounded = 0.0               # seconds of sound this turn has put out
        self._feeling = ""                # how she feels this turn: the voice is told with each line
        self._answering = ""              # what was heard and is being answered now
        self._carry: list = []            # the sound of what they had said when they went on talking: heard with what they say next
        self._joining = False             # an answer they went on over is being dropped: its sound is on its way to _carry
        self._speech_n = 0                # phrases long enough to be speech, counted as each begins
        self._mark: int | None = None     # that count when the phrase now being answered ended
        self._judged = threading.Event()  # the phrase before has been made out: phrases are, in the order said
        self._judged.set()
        self._turn_t0: float | None = None   # for the "First audio" latency
        self._mode_lock = threading.Lock()
        self._pending_agentic_mode: bool | None = None

        self._preview_decoded = 0             # frames already previewed


    def _emit(self, kind: str, text: str = "", data=None) -> None:
        self.on_event(Event(kind, text, data))
        timeline = getattr(self, "timeline", None)
        if timeline is not None:
            timeline.saw(kind, text, data)


    @contextmanager
    def _turn(self, cut: bool = False):
        """One turn has the floor from its words to its end, and says when it
        is over: ``("turn", "end")``, after everything else it emits and before
        the next turn's words. ``cut``: a reply that is on its way gives way to
        this turn first (BARGE_MODE "stop"), as it does to a voice over it."""
        if (cut and dxr.BARGE_MODE == "stop"
                and (self._floor.locked() or self._respond_lock.locked())):
            self.force_listen()
        with self._floor:
            self._sounded = 0.0
            self._feeling = ""
            try:
                yield
            except Exception as exc:
                # said before the turn is over, so whoever shows the turn can
                # show that it failed
                self._emit("status", f"error: {exc}")
                exc.told = True
                raise
            finally:
                self._emit("turn", "end")


    def load(self) -> None:
        """Load perception/speech nodes and connect vision to the brain."""
        t0 = time.perf_counter()

        # Hearing loads beside the voice and the model, not after them.
        hearing = self._decoder.submit(
            self.node_stt.load, self._say, model_name=self.config.stt_model)
        # ponytail: the voice stays on this thread.  An MLX voice loaded on a
        # worker crashes the process at exit, and its stdout redirect races
        # llama's.  Load it in a process of its own if start-up must shrink.
        self.node_tts.load(
            self._say,
            voice=self.config.kokoro_voice,
            language=self.config.kokoro_language,
        )
        handler = self.node_vision.load(
            self.want_vision,
            self._say,
            model_path=self.config.vision_mmproj_path,
        )
        self.vision_ready = self.node_vision.ready
        # Warm the exact tool schema used for real turns. External TTS tools
        # stay hidden because final speech belongs to this engine's own node.
        with multimodal_output_scope():
            self.node_llm.load(
                handler,
                self._say,
                model_path=self.config.fallback_llm_model_path,
                system_prompt=self._system_prompt(),
            )
        self.llm = getattr(self.node_llm, "llm", None)
        hearing.result()                    # a part that failed fails start-up
        self.tts = self.node_tts.tts
        self.stt = self.node_stt.model
        self._vad = SileroVad(self.config.silero_model_path)

        if self.audio_mode in ("quasi", "full") and lifecycle.open_duplex_device(self):
            self._barge_vad = SileroVad(self.config.silero_model_path)
            if self.audio_mode == "full":
                self._sann = StreamAnnotator()
                self._seng = IncrementalTranscriber(self.stt)

                def _on_commit(a):
                    self._sann.label(a)
                    self._label_q.append({**(self._sann.last or {}),
                                          "_fp": self._sann.last_fp})
                self._seng.on_commit_audio = _on_commit
                self._sgov = StreamGovernor()
                self._sanchor = DriftAnchor()
            self._ear_thread = threading.Thread(
                target=(self._ear_loop_full if self.audio_mode == "full"
                        else self._ear_loop_quasi), daemon=True)
            self._ear_thread.start()
        self._emit("session", "Audio", self.audio_mode)

        # Each node owns exactly one warmup inside ``load``. In particular the
        # AgentRuntime adapter warms directly, so no synthetic turn enters its
        # transcript. Do not repeat STT/TTS inference here.
        self._say(f"primed in {(time.perf_counter() - t0) * 1000:.0f} ms")
        self._preview_thread = threading.Thread(
            target=self._preview_loop,
            daemon=True,
            name="multimodal-live-preview",
        )
        self._preview_thread.start()
        self._emit("status", "ready")
        self._emit("state", "listening")


    def _preview_loop(self) -> None:
        return hearing._preview_loop(self)


    def _preview_pass(self) -> None:
        return hearing._preview_pass(self)


    def _say(self, msg: str) -> None:
        return speech_output._say(self, msg)


    def send_text(self, text: str) -> None:
        return conversation.send_text(self, text)


    def attach_image(self, data_uri: str) -> None:
        """Hold one image for the next turn, whether typed or spoken."""
        if not data_uri:
            return
        # Only announce the TRANSITION. A live camera calls this once a
        # second, and a status line that repeats every second is a status
        # line nobody reads.
        first = self._pending_image is None
        self._pending_image = data_uri
        if first:
            self._emit("status", "image attached to your next message")


    def push_audio(self, frame: np.ndarray) -> None:
        return hearing.push_audio(self, frame)


    def open_microphone(self, device=None):
        return hearing.open_microphone(self, device)


    def _push_frame(self, frame: np.ndarray) -> None:
        return hearing._push_frame(self, frame)


    def _drop_phrase(self) -> None:
        return hearing._drop_phrase(self)


    def _picked_up(self) -> None:
        return hearing._picked_up(self)


    def _gone(self) -> bool:
        return hearing._gone(self)


    def _finish_phrase(self) -> None:
        return hearing._finish_phrase(self)


    def _heard(self, audio: np.ndarray, early, mark: int, before: threading.Event, judged: threading.Event) -> None:
        return hearing._heard(self, audio, early, mark, before, judged)


    def end_phrase(self) -> None:
        return hearing.end_phrase(self)


    def _carry_on(self, audio: np.ndarray) -> None:
        return conversation._carry_on(self, audio)


    def _take_carry(self) -> list:
        return conversation._take_carry(self)


    def _on_turn(self, audio: np.ndarray, early=None, mark: int | None=None, judged: threading.Event | None=None) -> None:
        return conversation._on_turn(self, audio, early, mark, judged)


    def _answer_heard(self, command: str, mark: int | None, t_end: float | None, turns: list, audio: np.ndarray | None=None) -> None:
        return conversation._answer_heard(self, command, mark, t_end, turns, audio)


    def _respond(self, command: str, t_end: float | None=None, turns: list | None=None, *, input_modality: str='speech') -> None:
        return conversation._respond(self, command, t_end, turns, input_modality=input_modality)


    def _respond_locked(self, command: str, t_end: float, turns: list | None, *, input_modality: str='speech') -> None:
        return conversation._respond_locked(self, command, t_end, turns, input_modality=input_modality)


    def _system_prompt(self) -> str:
        return conversation._system_prompt(self)


    def _answer(self, user_text: str, image, on_delta=None) -> str:
        return conversation._answer(self, user_text, image, on_delta)


    def _remember(self, user_text: str, reply: str) -> None:
        return conversation._remember(self, user_text, reply)


    @property
    def _history(self) -> list:
        return conversation._history(self)


    def _tick_hold(self) -> None:
        return conversation._tick_hold(self)


    def _held(self, text: str, turns: list, alone: bool=False) -> None:
        return conversation._held(self, text, turns, alone)


    def _dismiss(self) -> None:
        return conversation._dismiss(self)


    def set_paused(self, paused: bool) -> None:
        return lifecycle.set_paused(self, paused)


    def set_barge_mode(self, mode: str) -> None:
        return lifecycle.set_barge_mode(self, mode)


    def configure_duplex(self, options: dict) -> dict:
        return lifecycle.configure_duplex(self, options)


    def duplex_status(self) -> dict:
        return lifecycle.duplex_status(self)


    def set_agentic_tools(self, enabled: bool) -> None:
        return lifecycle.set_agentic_tools(self, enabled)


    def switch_session(self, session_key: str, extra_prompt: str='', *, voice: str | None=None, warmup: bool=True) -> None:
        return lifecycle.switch_session(self, session_key, extra_prompt, voice=voice, warmup=warmup)


    def observe(self, events):
        return lifecycle.observe(self, events)


    def update_persona(self, extra_prompt, *, voice=None):
        return lifecycle.update_persona(self, extra_prompt, voice=voice)


    def prime(self, examples: Any) -> None:
        return lifecycle.prime(self, examples)


    @property
    def sample_rate(self) -> int:
        return speech_output.sample_rate(self)


    def synth(self, text: str, *, voice: str | None=None):
        return speech_output.synth(self, text, voice=voice)


    def read_aloud(self, text: str) -> None:
        return speech_output.read_aloud(self, text)


    def play_audio(self, sound, rate: int, *, marks=(), cues=(), text: str = "") -> None:
        return speech_output.play_audio(self, sound, rate, marks=marks, cues=cues, text=text)


    def set_voice(self, voice: str) -> None:
        return lifecycle.set_voice(self, voice)


    @property
    def scene_status(self):
        return scene_player.scene_status(self)


    def continue_scene(self, text: str) -> None:
        return scene_player.continue_scene(self, text)


    def perform(self, script, fit=None) -> None:
        return scene_player.perform(self, script, fit)


    def stage(self, script, fit=None) -> int:
        return scene_player.stage(self, script, fit)


    def _scene_part(self, lines) -> str:
        return scene_player._scene_part(self, lines)


    def _scene_reply(self, said: str) -> None:
        return scene_player._scene_reply(self, said)


    def end_scene(self) -> None:
        return scene_player.end_scene(self)


    def _speak_scene(self, lines) -> None:
        return scene_player._speak_scene(self, lines)


    def feel(self, feeling: str) -> None:
        return speech_output.feel(self, feeling)


    def _voice(self, text: str):
        return speech_output._voice(self, text)


    def _sound_of(self, line):
        return speech_output._sound_of(self, line)


    def call_example(self, name: str, args: dict) -> str:
        return lifecycle.call_example(self, name, args)


    def report(self) -> dict:
        return lifecycle.report(self)


    def force_listen(self) -> None:
        return lifecycle.force_listen(self)


    def _ear_loop_quasi(self) -> None:
        return hearing._ear_loop_quasi(self)


    def _ear_loop_full(self) -> None:
        return hearing._ear_loop_full(self)


    def _first_audio(self) -> None:
        return speech_output._first_audio(self)


    def _speak_duplex(self, sentences) -> None:
        return speech_output._speak_duplex(self, sentences)


    def _speak(self, text) -> None:
        return speech_output._speak(self, text)


    def close(self) -> None:
        return lifecycle.close(self)


    def _is_self_echo(self, heard: str) -> bool:
        return hearing._is_self_echo(self, heard)


MultimodalAgent = GemmaMultimodal
