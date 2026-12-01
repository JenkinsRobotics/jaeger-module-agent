"""Launch one Jaeger Agent in a robot's body, with the shared Nexus screen."""

import importlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import webbrowser
from . import arguments, microphone
from .device import Device
from .host import AgentHost
from ..ui.screen import Screen
from ..ui.worker import DeviceWorker
from ..ui.players import Players
from ..ui.robot.settings import SettingsStore
from ..ui.robot.avatar_choice import AvatarChoice
from ..ui.robot.library import Library


class Speaker:
    def play(self, samples, rate):
        import sounddevice

        sounddevice.play(samples, rate)

    def stop(self):
        import sounddevice

        sounddevice.stop()


def main(argv=None, *, root=None, face=None):
    args = arguments.parse(__doc__, argv)
    root = Path(root or args.project).resolve()
    state = (root / args.state_dir).resolve()
    state.mkdir(parents=True, exist_ok=True)
    if face is None and args.face_binding:
        sys.path.insert(0, str(root))
        face = importlib.import_module(args.face_binding)
    face = face or Library(root)
    settings_file = state / "settings.json"
    settings = SettingsStore(root / "avatar.toml", settings_file).load()
    avatar = None if args.bundle else args.avatar or settings["player"]["avatar"] or None
    os.environ["JAEGER_FULL_TOOLS"] = "1" if args.tools == "full" else "0"
    os.environ["JAEGER_TOOLSET_SCOPING"] = "0" if args.tools == "full" else "1"
    settings["player"]["avatar"] = avatar or ""
    if avatar:
        wear = AvatarChoice(face.AVATARS).body_request(avatar, settings["stream"])
    else:
        lock = json.loads((root / "avatar.lock.json").read_text())
        wear = dict(bundle=root / lock["directory"], checksum=lock["checksums_sha256"])

    class Host(AgentHost):
        def command(self, first):
            return [str(self.python), "-u", "-m", args.worker]

    host = Host(
        python=os.environ.get("JAEGER_AGENT_PYTHON") or sys.executable,
        log=state / "live-agent.log",
        cwd=root,
    )
    device = screen = stream = None
    worker = None
    closing = threading.Event()
    log = args.events.open("w") if args.events else None
    began, log_lock = time.monotonic(), threading.Lock()

    def event(row):
        if worker:
            worker.tell(row)
        if log:
            entry = {k: v for k, v in row.items() if k != "pcm"}
            with log_lock:
                log.write(
                    json.dumps({"at": round(time.monotonic() - began, 3), **entry}, default=str)
                    + "\n"
                )
                log.flush()

    windowed = not (args.no_window or args.browser or args.script)
    quasi = args.duplex == "quasi"
    try:
        device = Device(
            host,
            **wear,
            speaker=None if args.mute or quasi else Speaker(),
            session=root.name + "-live",
            workspace=state / "live-agent",
            on_event=event,
            hearing=args.hearing,
            **({"model": args.model} if args.model else {}),
            **({"audio_mode": "quasi", "mute": args.mute} if quasi else {}),
        )
        if device.body is None:
            raise RuntimeError("Install the animation module to open this robot’s body")
        stage = device.body.viewer if avatar else device.body.serve()
        if not avatar and args.face:
            stage = stage.split("&face=")[0] + f"&face={arguments.FACES[args.face]}"

        def popout(url, title):
            import webview

            webview.create_window(title, url, width=560, height=600)

        worker = DeviceWorker(device)
        screen = Screen(
            worker,
            {"name": device.name, "stage": stage, "look": avatar or "the pinned bundle"},
            root=root,
            face=face,
            settings_file=settings_file,
            settings=settings,
            device=device,
            players=Players(face, settings["players"]["most"], popout if windowed else None),
            port=args.port,
        ).start()
        print(f"Jaeger Agent: {screen.url}", flush=True)
        device.start()

        # The UI and Settings open while the model loads.
        def ready():
            nonlocal stream
            while not device.ready and not closing.is_set():
                if host.process is None or host.process.poll() is not None:
                    event(
                        {
                            "event": "status",
                            "text": host.why or f"Agent stopped. See {state / 'live-agent.log'}",
                        }
                    )
                    return
                time.sleep(0.1)
            if closing.is_set():
                return
            event({"event": "ready", "report": host.report})
            stream = microphone.listen(device, args.mic_file, quasi=quasi, off=args.no_mic)

        loader = threading.Thread(target=ready, daemon=True)
        loader.start()
        if args.browser:
            webbrowser.open(screen.url)

        def step(line):
            line = line.strip()
            if line in ("/quit", "/exit"):
                return False
            if line == "/stop":
                device.stop()
            elif line.startswith("/scene "):
                value = line[7:].strip()
                device.scene(
                    Path(value).read_text()
                    if "|" not in value and len(value) < 250 and Path(value).is_file()
                    else value
                )
            elif line:
                worker.send({"op": "text", "text": line})
            return True

        if args.script:
            loader.join()
            if not device.ready:
                raise RuntimeError(host.why or "The agent did not start")
            device.run(args.script.read_text().splitlines())
        elif windowed:
            import webview

            window = webview.create_window(
                device.name, screen.url, width=1440, height=900, background_color="#101720"
            )

            def typed():
                for line in sys.stdin:
                    if not step(line):
                        window.destroy()
                        break

            threading.Thread(target=typed, daemon=True).start()
            webview.start()
        else:
            for line in sys.stdin:
                if not step(line):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        closing.set()
        if stream:
            stream.stop()
            stream.close()
        if screen:
            screen.stop()
        if device:
            device.close()
        else:
            host.close()
        if log:
            log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
