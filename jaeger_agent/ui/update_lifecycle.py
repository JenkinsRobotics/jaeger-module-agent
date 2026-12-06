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
    for name in ("model", "hearing", "project", "name", "ui", "runtime-factory"):
        value = getattr(args, name.replace("-", "_"), None)
        if value:
            command.extend(["--" + name, str(value)])
    for name in getattr(args, "routes", None) or []:
        command.extend(["--routes", name])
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
    for name in ("project", "name", "ui", "runtime-factory"):
        value = getattr(args, name.replace("-", "_"), None)
        if value:
            command.extend(["--" + name, str(value)])
    for name in getattr(args, "routes", None) or []:
        command.extend(["--routes", name])
    if args.rich_tui:
        command.append("--rich-tui")
    return command
