"""Robot routes and lifecycle hosted by the same HTTP server as Nexus Operator.

The robot supplies its project root, manifest and face binding. No model,
renderer or hardware implementation lives in this context.
"""

from pathlib import Path
import threading
from .hardware import Hardware
from .players import Players
from .robot.settings import SettingsStore, check
from .robot.texts import Texts
from .robot.avatar_choice import AvatarChoice
from .robot.library import Library


class Screen:
    def __init__(
        self,
        worker,
        config=None,
        port=0,
        players=None,
        avatar=None,
        settings=None,
        device=None,
        *,
        root,
        face=None,
        manifest=None,
        settings_file=None,
        operator=None,
    ):
        self.worker, self.device, self.operator = worker, device, operator
        self.root = Path(root).resolve()
        self.face = face or Library(self.root)
        self.choice = AvatarChoice(self.face.AVATARS)
        self.settings_store = SettingsStore(
            manifest or self.root / "avatar.toml",
            settings_file or self.root / ".jaeger/settings.json",
        )
        self.settings = settings if settings is not None else self.settings_store.load()
        self.texts = Texts(self.root)
        self.players = players or Players(self.face, most=self.settings["players"]["most"])
        self._avatar = avatar
        self.restart = None
        self.lock = threading.RLock()
        self.hardware = Hardware(
            lambda: self.avatar.start().channel if hasattr(self.avatar, "channel") else None,
            lambda: self.settings["panel"],
        )
        self.config = {
            "name": "Jaeger",
            "stage": None,
            "tabs": [],
            "suggestions": [],
            "voice": False,
            "new_conversation": callable(getattr(getattr(worker, "device", None), "new_conversation", None)),
            "runtime": "operator" if operator else "body",
            **(config or {}),
        }
        self.config.setdefault("title", self.config["name"])
        self.http = None
        self.port = port

    @property
    def avatar(self):
        if self.operator:
            self.operator.avatar.snapshot()
            return self.operator.avatar.body
        return self.device.body if self.device else self._avatar

    @property
    def url(self):
        return f"http://127.0.0.1:{self.http.server_port}/"

    def start(self):
        from .host import create_server

        self.http = create_server(self.operator, self.port, screen=self)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.http = None
        self.players.close_all()

    def sync_avatar(self, avatar):
        """Keep operator avatar controls and project pages on the same selection."""
        if not self.operator:
            return
        with self.lock:
            self.face = Library(self.root, avatar.library_dir)
            self.choice = self.face.choice
            self.players.face = self.face
            self.settings["player"]["avatar"] = "/".join(
                filter(None, (avatar.pack, avatar.representation))
            )
            self.config["look"] = self.settings["player"]["avatar"]
            self.settings["stream"] = dict(
                width=avatar.width, height=avatar.height, fps=avatar.fps, gpu=avatar.gpu
            )

    def apply_settings(self, changes, *, force_avatar=False):
        check(changes)
        with self.lock:
            candidate = {
                table: {**values, **changes.get(table, {})}
                for table, values in self.settings.items()
            }
            wanted = candidate["player"]["avatar"]
            switch = force_avatar or any(candidate[t] != self.settings[t] for t in ("player", "stream"))
            if switch and not wanted:
                raise ValueError(
                    "Choose a pack/look to change the avatar or its stream while running"
                )
            wear = self.choice.body_request(wanted, candidate["stream"]) if switch else None
            file = self.settings_store.file
            saved = file.read_text() if file.exists() else None
            self.settings_store.save(
                {**changes, "player": candidate["player"], "stream": candidate["stream"]}
                if switch else changes
            )  # refuse unwritable settings before changing the live body
            try:
                if switch:
                    if self.operator:
                        previous = self.operator.settings.avatar
                        if force_avatar:
                            self.operator.avatar.close()
                        self.operator.configure_avatar(
                            {
                                **previous.model_dump(),
                                "enabled": True,
                                "pack": wear["pack"].name,
                                "representation": wear["representation"] or "",
                                "width": wear["width"],
                                "height": wear["height"],
                                "fps": wear["fps"],
                                "gpu": wear["gpu"],
                            }
                        )
                        state = self.operator.avatar.snapshot()
                        if state["error"]:
                            self.operator.configure_avatar(previous.model_dump())
                            raise ValueError(state["error"])
                    elif self.device:
                        self.device.swap_body(**wear)
                    else:
                        raise ValueError("No primary body is connected")
            except Exception:
                from .robot.settings import atomic_write

                if saved is None:
                    file.unlink(missing_ok=True)
                else:
                    atomic_write(file, saved)
                raise
            self.settings = candidate
            self.players.most = candidate["players"]["most"]
            self.config["look"] = wanted
            if switch and self.avatar:
                self.config.update(name=self.avatar.name, stage=self.avatar.viewer)
            return {"settings": self.settings, "restart": [], "stage": self.config.get("stage")}


def operator_screen(operator):
    """Expose robot pages around the existing primary runtime, without another worker."""

    class Worker:
        @property
        def ready(self):
            return operator.status in {"ready", "working"}

        @property
        def report(self):
            return (
                operator.engine.report()
                if operator.engine
                else {"agent": {"model": operator.settings.agent.model}}
            )

        @property
        def why(self):
            return operator.error or ""

        def listen(self):
            return operator.listen()

        def unlisten(self, q):
            operator.unlisten(q)

        def send(self, data):
            return operator.submit(data["text"]) if data.get("op") == "text" else operator.stop()

    class Device:
        def scene(self, script):
            return operator.perform(script)

    avatar = operator.settings.avatar
    root = getattr(operator, "project", None) or operator.root  # a robot project's own assets, scenes and avatar.toml
    face = Library(root, avatar.library_dir)
    screen = Screen(
        Worker(),
        {"name": operator.settings.robot_name},
        root=root,
        settings_file=operator.root / ".jaeger/settings.json",
        face=face,
        operator=operator,
        device=Device(),
    )
    screen.settings["player"]["avatar"] = "/".join(
        filter(None, (avatar.pack, avatar.representation))
    )
    screen.settings["stream"] = dict(
        width=avatar.width, height=avatar.height, fps=avatar.fps, gpu=avatar.gpu
    )
    operator.robot_screen = screen
    # The hosting launcher supplies a process restart; runtime start is a separate action.
    screen.restart = None
    return screen
