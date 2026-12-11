"""Validated, atomic configuration for the standalone robot application."""
import json
import os
import tempfile
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from ..core.config import AgentConfig
from ..core.integrations import Integration


class DuplexSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["onset", "sustained", "words", "dynamic"] = "words"   # safe with loudspeakers; dynamic and onset suit headphones
    sustained_ms: int = Field(default=260, ge=80, le=1200)
    neural_vad: bool = True
    echo_guard: bool = True
    speculative_hearing: bool = True
    aec: bool = True
    # Timings and thresholds of the listening loop; the engine holds the same ranges.
    onset_ms: int = Field(default=60, ge=20, le=400)
    cut_after_ms: int = Field(default=900, ge=300, le=3000)
    duck_percent: int = Field(default=25, ge=0, le=100)
    end_silence_ms: int = Field(default=650, ge=200, le=2000)
    early_end_ms: int = Field(default=300, ge=100, le=2000)
    early_decode_ms: int = Field(default=100, ge=40, le=1000)
    min_speech_ms: int = Field(default=220, ge=60, le=1000)
    start_percent: int = Field(default=30, ge=5, le=95)
    end_percent: int = Field(default=30, ge=5, le=95)
    loudness_milli: int = Field(default=15, ge=1, le=200)
    echo_match_percent: int = Field(default=55, ge=20, le=95)
    hearing_window_s: int = Field(default=30, ge=2, le=30)
    # Strict option: after this much quiet a turn must carry her name (or "Jaeger"). Off by default:
    # room_aware already lets the model stay out of talk that is not for it.
    wake_word: bool = False
    wake_after_s: int = Field(default=45, ge=5, le=3600)
    wake_words: str = Field(default="", max_length=200)
    camera: Literal["off", "asked", "always"] = "asked"
    room_aware: bool = True
    backchannels: str = Field(default="yeah yes yep yup uh huh mm hmm mhm mmhmm ok okay right sure i see got it oh wow cool nice really", max_length=400)


class VoiceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    speak_replies: bool = True
    microphone_enabled: bool = False
    voice: str = "af_heart"
    hearing: str = "base.en"
    input_device: int | str | None = None
    output_device: int | str | None = None
    # Where the voice goes: this machine's sound card (output_device), a client that plays the audio tap
    # (GET /api/realtime/audio), or nowhere. The last two keep a speaker's time without making a sound.
    output: Literal["device", "stream", "none"] = "device"
    output_latency_ms: float = Field(default=0.0, ge=-500, le=2000)   # how late the speaker is, for the playback position
    expression_cues: bool = False     # the model may write <emotion:x>, <gesture:x>, <gaze:x>; they go to the body, unspoken
    # quasi: open mic with echo cancelling, so she can be talked over; falls back to structured without pyaec
    audio_mode: Literal["plain", "structured", "quasi", "full"] = "quasi"
    output_mode: Literal["speech", "dynamic", "mirror"] = "speech"
    wake_required: bool = False
    barge_mode: Literal["stop", "continue"] = "stop"
    duplex: DuplexSettings = Field(default_factory=DuplexSettings)
    structured_context: bool = True
    vision_enabled: bool = False
    kokoro_language: str = Field(default="a", min_length=1, max_length=16)
    silero_model_path: str = ""
    vision_mmproj_path: str = ""


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["dark", "light", "system"] = "dark"
    text_size: Literal["small", "normal", "large"] = "normal"
    reduce_motion: bool = False
    send_with_enter: bool = True
    show_chat_activity: bool = False
    open_on_avatar: bool = False         # first launch shows the avatar panel instead of the conversation
    remember_avatar: bool = True         # Activate also saves the avatar as the startup default
    suggest_next_message: bool = False   # one extra model request after each reply (next_prompt.py)
    notify_tasks: bool = False
    show_dock_icon: bool = True
    window_on_top: bool = False
    quick_ask_hotkey: Literal["off", "ctrl-opt-j", "ctrl-opt-k", "ctrl-opt-space"] = "off"
    floating_input_hotkey: Literal["off", "ctrl-opt-j", "ctrl-opt-k", "ctrl-opt-space"] = "off"
    launch_at_login: bool = False
    app_name: str = Field(default="", max_length=40)   # empty: the launcher's title, else Jaeger Agent
    menu_text: Literal["status", "name_status", "name", "queue", "cpu", "none"] = "status"
    menu_attention: bool = True
    notify_attention: bool = True

    @model_validator(mode="after")
    def distinct_shortcuts(self):
        if self.quick_ask_hotkey != "off" and self.quick_ask_hotkey == self.floating_input_hotkey:
            raise ValueError("Quick Ask and Floating Input must use different shortcuts")
        return self


class AutomationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False


def default_agent():
    from ..core.policy import DEFAULT_LLM, LLMS
    choice = LLMS[DEFAULT_LLM]
    return AgentConfig(provider="llama_cpp", model=choice.path.stem, model_path=str(choice.path),
                       persist_sessions=True, record_history=True, helpers_enabled=True)


class DeepThinkSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    cooldown_s: int = Field(default=900, ge=60, le=86400)
    max_actions_per_hour: int = Field(default=2, ge=1, le=12)
    # Empty retains the primary model and provider. Policy always stays with the instance.
    model: str = Field(default="", max_length=300)
    model_path: str = Field(default="", max_length=2048)


class AvatarSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    library_dir: str = str(Path(__file__).parent / "avatars")
    pack: str = Field(default="jaeger", pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    representation: str = "mascot_2d"
    profile: str = ""
    apply_persona: bool = False
    use_voice: bool = True
    accent: str = Field(default="#5b8fff", pattern=r"^#[0-9a-fA-F]{6}$")
    width: int = Field(default=512, ge=16, le=2048)
    height: int = Field(default=512, ge=16, le=2048)
    fps: int = Field(default=30, ge=1, le=60)
    gpu: Literal["webgpu", "webgl"] = "webgpu"


class Appearance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Empty follows the current avatar; otherwise use this pack's profile card.
    agent_icon_pack: str = Field(default="", pattern=r"^(?:[a-z0-9][a-z0-9_-]{0,79})?$")
    app_icon: str = "legacy"
    menu_icon: str = "legacy"
    menu_style: Literal["classic", "control_center", "compact"] = "control_center"

    @field_validator("app_icon", "menu_icon")
    @classmethod
    def registered_icon(cls, value, info):
        from .identity import choice
        choice(value, info.field_name.removesuffix("_icon"))
        return value


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    robot_name: str = Field(default="Jaeger", min_length=1, max_length=80)
    robot_profile: str = Field(default="generic", pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    agent: AgentConfig = Field(default_factory=default_agent)
    avatar: AvatarSettings = Field(default_factory=AvatarSettings)
    avatar_default: AvatarSettings | None = None
    appearance: Appearance = Field(default_factory=Appearance)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    app: AppSettings = Field(default_factory=AppSettings)
    deepthink: DeepThinkSettings = Field(default_factory=DeepThinkSettings)
    automation: AutomationSettings = Field(default_factory=AutomationSettings)
    integrations: list[Integration] = Field(default_factory=list, max_length=32)


def load(path: Path) -> Settings:
    return Settings.model_validate_json(path.read_text()) if path.exists() else Settings()


def save(path: Path, settings: Settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".settings-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(settings.model_dump(), stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
