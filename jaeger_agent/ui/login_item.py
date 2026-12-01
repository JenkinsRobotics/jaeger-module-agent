"""One owned macOS login item. Configured only by an explicit settings edit."""
import os
from pathlib import Path
import plistlib
import sys
import tempfile

LABEL = "org.jenkinsrobotics.JaegerAgent.dev.login"


def configure(enabled, *, home=None):
    if sys.platform != "darwin":
        raise ValueError("Launch at login is available in the macOS app")
    home = Path(home or Path.home())
    app = home / "Applications/Jaeger Agent.app"
    target = home / "Library/LaunchAgents" / (LABEL + ".plist")
    if target.is_symlink():
        raise ValueError("Refusing to replace a linked login item")
    if not enabled:
        target.unlink(missing_ok=True)
        return
    if not app.is_dir():
        raise ValueError("Install Jaeger Agent.app in ~/Applications before enabling launch at login")
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {"Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-a", str(app)], "RunAtLoad": True}
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".jaeger-login-")
    try:
        with os.fdopen(fd, "wb") as stream:
            plistlib.dump(data, stream)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
