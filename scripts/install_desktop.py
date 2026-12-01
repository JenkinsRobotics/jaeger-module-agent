#!/usr/bin/env python3
"""Install a development-linked Jaeger Agent.app alongside other Jaeger apps.

Run with the Python environment containing jaeger-agent[desktop]. The bundle
keeps both identity designs and runs this checkout; rebuild only the web assets
after UI edits. This is a local development bundle, not a signed release.
"""
import argparse
import json
from pathlib import Path
import plistlib
import shlex
import shutil
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=Path.home() / "Applications/Jaeger Agent.app")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    parser.add_argument("--port", type=int, default=8791)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    app = args.destination.expanduser().resolve()
    if app.suffix != ".app":
        parser.error("Destination must be an .app bundle")
    contents = app / "Contents"
    info = contents / "Info.plist"
    identity = "org.jenkinsrobotics.JaegerAgent.dev"
    if app.exists() and (not info.exists() or plistlib.loads(info.read_bytes()).get("CFBundleIdentifier") != identity):
        parser.error("Destination belongs to another app; choose a different destination")
    for folder in [contents / "MacOS", contents / "Resources"]:
        folder.mkdir(parents=True, exist_ok=True)
    assets = root / "jaeger_agent/ui/static/identity"
    if not assets.is_dir():
        parser.error("Build the UI first: cd ui && npm ci && npm run build")
    shutil.copytree(assets, contents / "Resources/identity", dirs_exist_ok=True)
    shutil.copy2(assets / "legacy-app.icns", contents / "Resources/AppIcon.icns")
    # A copied interpreter keeps NSBundle, the Dock, and privacy prompts attached
    # to Jaeger Agent.app. Python libraries remain in the selected development venv.
    executable = contents / "MacOS/AgentPython"
    framework_python = Path(sys.base_prefix) / "Resources/Python.app/Contents/MacOS/Python"
    # Homebrew bin/python is a launcher that re-execs Python.app and loses our bundle identity.
    shutil.copy2(framework_python if framework_python.exists() else Path(sys.executable).resolve(), executable)
    site_paths = [p for p in sys.path if p.endswith("site-packages")]
    boot = contents / "Resources/boot.py"
    boot.write_text("import sys, site\n" + f"[site.addsitedir(p) for p in {site_paths!r}]\n" + f"sys.path[:0] = {json.dumps([str(root), *site_paths])}\n" +
                    "from jaeger_agent.ui.desktop import main\n" +
                    f"raise SystemExit(main({['--state-dir', str(args.state_dir.expanduser().resolve()), '--port', str(args.port), '--runtime-python', sys.executable]!r} + sys.argv[1:]))\n")
    launcher = contents / "MacOS/JaegerAgent"
    launcher.write_text("#!/bin/sh\n" + f"export PYTHONHOME={shlex.quote(sys.base_prefix)}\n" +
                        f"export PYTHONPATH={shlex.quote(str(root))}\n" +
                        'unset __PYVENV_LAUNCHER__\n' +
                        f'exec {shlex.quote(str(executable))} {shlex.quote(str(boot))} "$@"\n')
    launcher.chmod(0o755)
    from jaeger_agent import __version__
    info.write_bytes(plistlib.dumps({
        "CFBundleName": "Jaeger Agent", "CFBundleDisplayName": "Jaeger Agent",
        "CFBundleExecutable": "JaegerAgent", "CFBundleIdentifier": identity,
        "CFBundleIconFile": "AppIcon", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": __version__, "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Jaeger Agent uses the microphone when you enable robot hearing.",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    }))
    print(app)


if __name__ == "__main__":
    main()
