"""Reconstruct owned entry points with explicit identity and state across restart."""

import sys


def server_command(args, root):
    command = [
        sys.executable,
        "-m",
        "jaeger_agent.ui",
        "--port",
        str(args.port),
        "--state-dir",
        str(root.resolve()),
    ]
    for flag in ("no_open", "start"):
        if getattr(args, flag, False):
            command.append("--" + flag.replace("_", "-"))
    for name in ("model", "hearing", "project", "name"):
        value = getattr(args, name, None)
        if value:
            command.extend(["--" + name, str(value)])
    return command


def desktop_command(args, root, title):
    command = [
        sys.executable,
        "-m",
        "jaeger_agent.ui.desktop",
        "--port",
        str(args.port),
        "--state-dir",
        str(root.resolve()),
        "--runtime-python",
        args.runtime_python,
        "--title",
        title,
        "--page",
        "updates",
    ]
    for name in ("project", "name"):
        value = getattr(args, name, None)
        if value:
            command.extend(["--" + name, str(value)])
    if args.rich_tui:
        command.append("--rich-tui")
    return command
