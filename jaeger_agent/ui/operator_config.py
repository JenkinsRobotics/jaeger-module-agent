"""Config operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
from contextlib import nullcontext
import os
from ..core.integrations import Integrations
from . import settings as config
from .operator_state import BusyError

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
    self.emit("settings")  # Keep agent portraits in other open windows in sync.
    return self.avatar.snapshot()


def configure_chat(self, values):
    """Apply composer edits to current settings, preserving unrelated pages.

    Muting automatic replies is a presentation change: retain the primary
    model, conversation and loaded voice. Other runtime edits use apply().
    """
    if not values or set(values) - {"agent", "voice"}:
        raise ValueError("Expected agent or voice settings")
    with self.lock:
        duplex_hot = (set(values)=={"voice"} and isinstance(values["voice"],dict) and bool(values["voice"])
                      and set(values["voice"]) <= {"barge_mode", "duplex"}
                      and callable(getattr(self.engine,"configure_duplex",None)))
        if not duplex_hot:
            self._idle()
        data = self.settings.model_dump()
        for section, patch in values.items():
            if not isinstance(patch, dict):
                raise ValueError("Expected a settings object")
            patch=dict(patch)
            if section=="voice" and isinstance(patch.get("duplex"),dict):
                patch["duplex"]={**data["voice"]["duplex"],**patch["duplex"]}
            data[section].update(patch)
        if values.get("voice", {}).get("speak_replies") is True:
            data["voice"]["enabled"] = True
        settings = config.Settings.model_validate(data)
        hot = duplex_hot or (set(values) == {"voice"} and set(values["voice"]) == {"speak_replies"}
               and (self.engine is not None or not settings.voice.speak_replies))
        if hot:
            if duplex_hot:
                self.engine.configure_duplex(settings.voice.duplex.model_dump())
                self.engine.set_barge_mode(settings.voice.barge_mode)
            config.save(self.settings_path, settings)
            self.settings = settings
            if self.engine and not duplex_hot:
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
