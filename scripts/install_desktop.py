#!/usr/bin/env python3
"""Install a development-linked Jaeger Agent.app alongside other Jaeger apps.

Run with the Python environment containing jaeger-agent[desktop]. The bundle
keeps both identity designs and runs this checkout; rebuild only the web assets
after UI edits. The bundle is ad-hoc signed for local use, not a notarized release.
"""
import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=Path.home() / "Applications/Jaeger Agent.app")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--runtime-python", type=Path, default=Path(sys.executable),
                        help="Python environment for the operator service (defaults to this environment)")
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
    assets = root / "jaeger_agent/ui/static/identity"
    if not assets.is_dir():
        parser.error("Build the UI first: cd ui && npm ci && npm run build")
    library = Path(sys.base_prefix) / "Python"
    if not library.is_file():
        parser.error("Desktop installation requires a macOS framework build of Python")
    runtime_python = args.runtime_python.expanduser().absolute()
    if not runtime_python.is_file():
        parser.error("The operator Python executable does not exist")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    subprocess.run(["xcrun", "--find", "clang"], check=True, stdout=subprocess.DEVNULL)
    for folder in [contents / "MacOS", contents / "Resources"]:
        folder.mkdir(parents=True, exist_ok=True)
    shutil.copytree(assets, contents / "Resources/identity", dirs_exist_ok=True)
    shutil.copy2(assets / "legacy-app.icns", contents / "Resources/AppIcon.icns")
    # A native executable embeds Python without re-exec, keeping Launch Services,
    # menu scenes, Dock activation and the Info.plist on one application identity.
    launcher = contents / "MacOS/JaegerAgent"
    subprocess.run(["xcrun", "clang", "-framework", "Cocoa", str(root / "scripts/macos_launcher.m"),
                    "-o", str(launcher)], check=True)
    (contents / "MacOS/AgentPython").unlink(missing_ok=True)
    (contents / "Resources/python-runtime.json").write_text(json.dumps({
        "home": sys.base_prefix, "library": str(library),
    }))
    site_paths = [p for p in sys.path if p.endswith("site-packages")]
    boot = contents / "Resources/boot.py"
    boot.write_text("import sys, site, os\nos.environ['JAEGER_MANAGED_INSTALL'] = 'application-bundle'\n" + f"[site.addsitedir(p) for p in {site_paths!r}]\n" + f"sys.path[:0] = {json.dumps([str(root), *site_paths])}\n" +
                    "from jaeger_agent.ui.desktop import main\n" +
                    f"raise SystemExit(main({['--state-dir', str(args.state_dir.expanduser().resolve()), '--port', str(args.port), '--runtime-python', str(runtime_python)]!r} + sys.argv[1:]))\n")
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
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    print(app)


if __name__ == "__main__":
    main()
