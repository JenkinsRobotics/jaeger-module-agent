"""Window recovery and the development app's actual executable identity."""
from pathlib import Path
import plistlib
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

from jaeger_agent.ui.native_window import present


def rect(x, y, width, height):
    return NS(origin=NS(x=x, y=y), size=NS(width=width, height=height))


@pytest.mark.parametrize("other_display", [False, True])
def test_reopen_restores_minimized_window_on_invoking_display(monkeypatch, other_display):
    calls = []
    area = rect(0, 30, 1400, 900)
    screen = NS(frame=lambda: area, visibleFrame=lambda: area)
    original = rect(3000, 0, 1600, 1000) if other_display else rect(100, 100, 800, 600)
    native = NS(
        frame=lambda: original, screen=lambda: None if other_display else screen,
        setFrame_display_=lambda frame, display: calls.append(("frame", frame)),
        isMiniaturized=lambda: True, deminiaturize_=lambda _: calls.append("restore"),
        makeKeyAndOrderFront_=lambda _: calls.append("front"),
    )
    app = NS(unhide_=lambda _: calls.append("unhide"), activateIgnoringOtherApps_=lambda _: calls.append("activate"))
    monkeypatch.setitem(sys.modules, "AppKit", NS(
        NSApplication=NS(sharedApplication=lambda: app), NSEvent=NS(mouseLocation=lambda: (500, 400)),
        NSScreen=NS(screens=lambda: [screen]), NSPointInRect=lambda *_: True,
        NSContainsRect=lambda *_: not other_display, NSMakeRect=rect,
    ))
    present(NS(native=native))
    assert calls[-4:] == ["unhide", "restore", "front", "activate"]
    if other_display:
        frame = calls[0][1]
        assert (frame.origin.x, frame.origin.y, frame.size.width, frame.size.height) == (0, 30, 1400, 900)
    else:
        assert len(calls) == 4  # Preserve the user's existing on-screen placement.


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS native bundle")
def test_installed_launcher_keeps_bundle_identity_and_forwards_arguments(tmp_path):
    root = Path(__file__).resolve().parents[1]
    app = tmp_path / "Agent test.app"
    subprocess.run([sys.executable, str(root / "scripts/install_desktop.py"),
                    "--destination", str(app), "--state-dir", str(tmp_path / "state")],
                   check=True, capture_output=True, text=True)
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    binary = app / "Contents/MacOS" / info["CFBundleExecutable"]
    assert not binary.read_bytes().startswith(b"#!")
    signature = subprocess.run(["codesign", "--display", "-v", str(app)], check=True, capture_output=True, text=True)
    assert f"Identifier={info['CFBundleIdentifier']}" in signature.stderr
    subprocess.run(["codesign", "--verify", "--strict", str(app)], check=True, capture_output=True)
    help_result = subprocess.run([str(binary), "--help"], check=True, capture_output=True, text=True, timeout=15)
    assert "--rich-tui" in help_result.stdout
    assert "--runtime-python" in help_result.stdout
    assert not (app / "Contents/MacOS/AgentPython").exists()
