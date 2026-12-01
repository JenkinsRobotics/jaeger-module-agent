"""Nexus desktop: a webview and native chrome around the operator service.

The service owns inference on its process's main thread; the desktop owns the
native event loop. Reopening a window reuses the service, never a second brain.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

PAGES = frozenset({"chat", "tasks", "device", "voice", "models", "integrations",
                   "memory", "tools", "skills", "settings", "appearance"})


class Client:
    def __init__(self, port):
        if not 1 <= port <= 65535:
            raise ValueError("Invalid port")
        self.url = f"http://127.0.0.1:{port}"

    def request(self, path, body=None):
        request = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-Jaeger-Request": "1"})
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response)

    def running(self, root):
        try:
            state = self.request("/health")
        except (OSError, ValueError):
            return False
        if state.get("application") != "jaeger-agent" or state.get("state_dir") != str(root):
            raise RuntimeError("This port belongs to another application or Agent workspace; choose another port")
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    ap.add_argument("--runtime-python", default=sys.executable)
    ap.add_argument("--rich-tui", action="store_true", help="Open the original Rich TUI surface")
    ap.add_argument("--page", choices=sorted(PAGES), default="chat")
    args = ap.parse_args(argv)
    import webview  # optional desktop extra; never imported by embedded runtime
    root = args.state_dir.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    client = Client(args.port)
    child = None
    log = None
    if not client.running(root):
        log = (root / "operator.log").open("a")
        env = os.environ.copy()
        env.pop("PYTHONHOME", None)
        env.pop("__PYVENV_LAUNCHER__", None)
        child = subprocess.Popen([args.runtime_python, "-m", "jaeger_agent.ui", "--no-open", "--start",
                                  "--port", str(args.port), "--state-dir", str(root)],
                                 env=env, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 20
        while not client.running(root):
            if child.poll() is not None or time.monotonic() > deadline:
                child.terminate()
                raise RuntimeError(f"Operator did not start; see {root / 'operator.log'}")
            time.sleep(.15)
    window = webview.create_window("Jaeger Agent", client.url + "/#" + args.page, width=1440, height=960,
                                   min_size=(680, 500), background_color="#111722", hidden=args.rich_tui)
    rich = webview.create_window("Jaeger Agent — Rich TUI", client.url + "/?surface=tui", width=760, height=660, min_size=(400, 320), background_color="#0b0e14", hidden=not args.rich_tui)
    native = []
    quitting = False

    def quit_app():
        nonlocal quitting
        if quitting:
            return
        quitting = True
        window.destroy()
        rich.destroy()
        if sys.platform == "darwin":
            import AppKit
            from PyObjCTools import AppHelper
            def finish():
                # stop() can leave Cocoa waiting for its next event after the
                # last window closes. Wake it so the owned service is reaped.
                AppKit.NSApp.stop_(None)
                event = AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                    AppKit.NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0)
                AppKit.NSApp.postEvent_atStart_(event, True)
            AppHelper.callAfter(finish)

    def ready():
        if sys.platform == "darwin":
            from PyObjCTools import AppHelper
            from .native import install
            AppHelper.callAfter(lambda: native.append(install(window, client, quit_app, rich)))

    def closing():
        if native and not quitting:
            window.hide()
            return False  # Close hides; Cmd+Q/menu Quit ends this desktop instance.
        return True

    window.events.closing += closing
    def closing_rich():
        if native and not quitting:
            rich.hide()
            return False
        return True
    rich.events.closing += closing_rich
    if sys.platform == "darwin":
        signal.signal(signal.SIGTERM, lambda *_: quit_app())
    try:
        webview.start(ready)
    finally:
        if child and child.poll() is None:
            # Stop only the child we started. An attached service belongs to its host.
            child.send_signal(signal.SIGINT)
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
        if log:
            log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
