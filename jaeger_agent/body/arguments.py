"""the robot's command line, and the one it starts itself again with."""

import argparse
import os
from pathlib import Path

DEFAULT_WORKER = "jaeger_agent.body.loop"  # Jaeger Agent's voice loop; --worker jaeger_omni_v2.avatar_loop for Omni
FACES = {
    "eyes": "",
    "mouth": "mochi_mouth",
    "lips": "mochi_lips",
    "wave": "mochi_wave",
}  # the renderer's own faces for the robot's eyes


def parse(doc, argv=None):
    args = argparse.ArgumentParser(description=doc.splitlines()[0])
    args.add_argument(
        "--mute",
        action="store_true",
        help="no sound from the speaker (the face still moves in time)",
    )
    args.add_argument("--no-mic", action="store_true", help="typed words only")
    args.add_argument(
        "--duplex",
        choices=("half", "quasi"),
        default="half",
        help="half: the mic shuts while the robot speaks; quasi: the agent's own echo-cancelling mic and speaker, so you can cut in",
    )
    args.add_argument(
        "--full-duplex",
        dest="duplex",
        action="store_const",
        const="quasi",
        help="the same as --duplex quasi",
    )
    args.add_argument(
        "--worker",
        default=os.environ.get("JAEGER_AGENT_WORKER", DEFAULT_WORKER),
        help="voice loop module (default: jaeger_agent.body.loop, Jaeger Agent; jaeger_omni_v2.avatar_loop for Omni)",
    )
    args.add_argument(
        "--mic-file",
        type=Path,
        help="a WAV played in as the microphone, for a run with nobody there",
    )
    args.add_argument(
        "--no-window", action="store_true", help="open no window; the addresses are printed"
    )
    args.add_argument(
        "--browser",
        action="store_true",
        help="open the robot's page in a browser tab instead of its own window",
    )
    args.add_argument(
        "--avatar",
        metavar="PACK[/LOOK]",
        help="the avatar to wear, from any pack in avatars/ (dev/tools/show_look.py --list); default: [config.player] avatar in avatar.toml, else the pinned bundle",
    )
    args.add_argument(
        "--tools",
        choices=("full", "short"),
        default="full",
        help="full (the default): the agent starts with every Jaeger Agent tool, as a robot's agent should; short: its small core list, which loads about 30 s sooner and which the model widens when it needs to",
    )
    args.add_argument(
        "--bundle",
        action="store_true",
        help="wear the pinned bundle (avatar.lock.json) whatever avatar.toml says",
    )
    args.add_argument(
        "--face",
        choices=FACES,
        help="another of the faces the bundle ships; the default is the pack's own (wave)",
    )
    args.add_argument("--script", type=Path, help="steps to run once the agent is ready, then quit")
    args.add_argument(
        "--events", type=Path, help="write everything that happens to this file, one JSON line each"
    )
    args.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="robot project root (manifest, assets and pack binding)",
    )
    args.add_argument(
        "--state-dir",
        type=Path,
        default=Path(".jaeger"),
        help="state folder relative to the project, or an absolute path",
    )
    args.add_argument(
        "--face-binding",
        help="optional project module providing pack_looks/open_pack_body/open_asset_body/asset_path",
    )
    args.add_argument("--port", type=int, default=0)
    args.add_argument("--model", help="local model key or installed model filename")
    args.add_argument("--hearing", default="large-v3-turbo")
    return args.parse_args(argv)


def restart_arguments(argv):
    """The command line for starting again from the app: the same, without the avatar it was started with, so the
    avatar chosen in the app (saved in .mochi/settings.json) is the one worn."""
    kept, skip = [], False
    for word in argv:
        if skip:
            skip = False
        elif word == "--avatar":
            skip = True
        elif not (word.startswith("--avatar=") or word == "--bundle"):
            kept.append(word)
    return kept
