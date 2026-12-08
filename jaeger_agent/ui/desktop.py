"""Nexus desktop: a webview and native chrome around the operator service.

The service owns inference on its process's main thread; the desktop owns the
native event loop. Reopening a window reuses the service, never a second brain.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import urllib.request

PAGES = frozenset({"chat", "tasks", "board", "efficiency", "subagents", "cadence", "proposals", "capabilities", "permissions", "embodiment", "device", "voice", "models", "integrations",
                   "memory", "tools", "skills", "settings", "appearance", "workspace",
                   "instructions", "helpers", "menubar", "avatars", "demo", "editors", "outputs",
                   "assets", "perform", "system", "display-settings", "goals", "scheduled", "scenes", "sequences", "bitmaps",
                   "settings-home", "desktop-settings", "preferences", "runtime-settings", "audio-settings", "avatar-settings",
                   "data-settings", "credentials", "updates", "about", "diagnostics", "shortcuts",
                   "config-integrations", "config-tools", "config-skills"})
PAGES = PAGES | frozenset("config-" + page for page in (
    "integrations", "tools", "skills", "cadence", "scheduled", "avatars", "device", "outputs",
    "workspace", "board", "tasks", "goals", "subagents", "proposals", "perform", "chat", "demo", "system"))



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

    def icon(self, slot):
        with urllib.request.urlopen(self.url + f"/api/identity/{slot}.png", timeout=3) as response:
            return response.read(256_000)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    ap.add_argument("--runtime-python", default=sys.executable)
    ap.add_argument("--runtime-factory", default=None, help="Installed backend package.module:factory")
    ap.add_argument("--rich-tui", action="store_true", help="Open the original Rich TUI surface")
    ap.add_argument("--page", choices=sorted(PAGES), default="chat")
    ap.add_argument("--project", type=Path, default=None, help="A robot project's folder: its packs, assets and avatar.toml (project.py)")
    ap.add_argument("--name", default=None, help="The robot's name in a new state folder, and the windows' title unless --title is given")
    ap.add_argument("--title", default=None, help="The windows' title, for an app whose name is not its robot's")
    ap.add_argument("--ui", type=Path, default=None, help="Serve an app's own build of the pages from this folder")
    ap.add_argument("--routes", action="append", default=[], metavar="MODULE", help="A module with the app's own routes; may be given again")
    args = ap.parse_args(argv)
    import webview  # optional desktop extra; never imported by embedded runtime
    webview.settings["ALLOW_DOWNLOADS"] = True  # Workspace exports use the native save dialog.
    root = args.state_dir.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("jaeger_agent.desktop")
    logger.setLevel(logging.INFO)
    log_handler = logging.FileHandler(root / "desktop.log")
    log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(log_handler)
    client = Client(args.port)
    service = None
    log = None
    if not client.running(root):
        log = (root / "operator.log").open("a")
        env = os.environ.copy()
        env.pop("PYTHONHOME", None)
        env.pop("__PYVENV_LAUNCHER__", None)
        env["JAEGER_DESKTOP_PID"] = str(os.getpid())
        env["JAEGER_APP_TITLE"] = args.title or args.name or "Jaeger Agent"   # the service tells the pages; Settings can rename it
        env["JAEGER_DESKTOP_RESTART_FILE"] = str(root / ".updates/desktop-request.json")
        from .service_process import ServiceProcess
        service = ServiceProcess([args.runtime_python, "-m", "jaeger_agent.ui", "--no-open", "--start",
                                  "--port", str(args.port), "--state-dir", str(root),
                                   *(["--runtime-factory", args.runtime_factory] if args.runtime_factory else []),
                                   *(["--project", str(args.project.expanduser().resolve())] if args.project else []),
                                   *(["--name", args.name] if args.name else []),
                                   *(["--ui", str(args.ui.expanduser().resolve())] if args.ui else []),
                                   *[part for name in args.routes for part in ("--routes", name)]],
                                 env, log, client, root, logger)
        service.start()
    def inset(path):   # on macOS the page draws under the title bar (titlebar.py)
        from .titlebar import QUERY
        return path if sys.platform != "darwin" else path + ("&" if "?" in path else "?") + QUERY
    from .display_windows import DisplayWindows
    displays = DisplayWindows(webview.create_window, client.url, root / "display_windows.json")
    class ChatNavigation:
        def desktop_status(self):
            return dict(native[0].health) if native else {"menu_ready": False, "error": native_error[0]}
        def open_display(self, key, name, size):
            return displays.open(key, name, size)
        def close_display(self, key):
            return displays.close(key)
        def open_displays(self):
            return displays.open_ids()
        def display_startup(self, key, on, name, size):
            return displays.set_startup(key, bool(on), name, size)
        def startup_displays(self):
            return displays.startup_ids()
        def open_page(self, page):
            if page not in PAGES:
                raise ValueError("Unknown Agent page")
            if native:
                from PyObjCTools import AppHelper
                AppHelper.callAfter(native[0].show, page)
            else:
                window.show()
                window.evaluate_js("location.hash=" + json.dumps(page))
        def open_chat(self):
            if native:
                from PyObjCTools import AppHelper
                AppHelper.callAfter(native[0].quick_ask)
            else:
                quick.show()
                quick.evaluate_js("document.querySelector('.composer textarea')?.focus()")
        def open_floating(self):
            if native:
                from PyObjCTools import AppHelper
                AppHelper.callAfter(native[0].floating_input)
            else:
                floating.show()
        def hide_floating(self):
            if native:
                native[0].floating.hide()
            else:
                floating.hide()
        def resize_floating(self, height):
            if native:
                from PyObjCTools import AppHelper
                AppHelper.callAfter(native[0].floating.resize, height)
    displays.api = ChatNavigation()
    title = args.title or args.name or "Jaeger Agent"
    window = webview.create_window(title, client.url + inset("/") + "#" + args.page, width=1440, height=960,
                                   min_size=(680, 500), background_color="#111722", hidden=True, js_api=ChatNavigation())
    rich = webview.create_window(title + " — Rich TUI", client.url + "/?surface=tui", width=760, height=660, min_size=(400, 320), background_color="#0b0e14", hidden=True, js_api=ChatNavigation())
    quick = webview.create_window(title + " — Chat", client.url + inset("/?surface=quick"), width=840, height=760, min_size=(390, 420), background_color="#111722", hidden=True, js_api=ChatNavigation())
    floating = webview.create_window(title + " — Floating Input", client.url + "/?surface=floating",
                                    width=720, height=112, min_size=(360, 112), hidden=True, frameless=True,
                                    easy_drag=False, resizable=False, on_top=True, transparent=True, js_api=ChatNavigation())
    # Created after the main window, which stays pywebview's first (application) window.
    # The app's windows stay hidden until the agent is loaded, warmed and primed (splash.watch).
    from . import splash as boot_splash
    splash = webview.create_window(title, html=boot_splash.page(title, client.url + "/api/identity/app.png"),
                                   width=780, height=540, frameless=True, easy_drag=True, resizable=False,
                                   on_top=True, transparent=True, background_color="#000000")
    booted = threading.Event()
    native = []
    native_error = [""]
    quitting = False

    def quit_app():
        nonlocal quitting
        if quitting:
            return
        quitting = True
        if native:
            native[0].timer.invalidate()
        displays.close_all()
        if not booted.is_set():
            splash.destroy()
        window.destroy()
        rich.destroy()
        quick.destroy()
        floating.destroy()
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

    def relaunch_desktop():
        from ..updates.restart import launch
        from .update_lifecycle import desktop_command
        command = desktop_command(args, root, title)
        launch(root, command, [os.getpid(), service.child.pid],
               health_url=client.url + "/api/updates", state_dir=root)
        if sys.platform == "darwin":
            from PyObjCTools import AppHelper
            AppHelper.callAfter(quit_app)
        else:
            quit_app()

    if service:
        service.on_restart = relaunch_desktop

    restored = []
    def ready():
        if not booted.is_set():               # a hidden page's load event; the splash's watch calls back when booted
            return
        if not restored:                      # startup displays open once, when the app's first window is up
            restored.append(True)
            threading.Thread(target=displays.restore, daemon=True, name="display-windows").start()
        if sys.platform == "darwin":
            from PyObjCTools import AppHelper
            from .native import install
            def attach():
                if native:
                    return
                from .titlebar import draw_under
                for shown in (window, quick):
                    try:
                        draw_under(shown)
                    except Exception:               # the window still works with its ordinary title bar
                        import traceback
                        traceback.print_exc()
                try:
                    native.append(install(window, client, quit_app, rich, quick, floating))
                    native_error[0] = ""
                    logger.info("Native menu created; checking macOS attachment")
                    from .native_window import present
                    present(rich if args.rich_tui else window)
                except Exception as exc:
                    native_error[0] = str(exc)
                    logger.exception("Menu bar installation failed")
                    import traceback
                    traceback.print_exc()
            AppHelper.callAfter(attach)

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
    def closing_quick():
        if native and not quitting:
            quick.hide()
            return False
        return True
    quick.events.closing += closing_quick
    def closing_floating():
        if not quitting:
            if native:
                native[0].floating.hide()
            else:
                floating.hide()
            return False
        return True
    floating.events.closing += closing_floating
    if sys.platform == "darwin":
        signal.signal(signal.SIGTERM, lambda *_: quit_app())
    # pywebview.start's callback runs before Cocoa creates the windows and its
    # delegate. Attach native chrome after a window is shown instead.
    window.events.shown += ready
    rich.events.shown += ready
    # Some WebKit/pywebview versions report shown before native setup finishes.
    # Retry on page load too; the main-thread attach guard keeps this idempotent.
    window.events.loaded += ready
    rich.events.loaded += ready
    def show_app():
        booted.set()
        (rich if args.rich_tui else window).show()
        ready()
    try:
        webview.start(boot_splash.watch, (client, splash, show_app))
    finally:
        if service:
            service.close()
        if log:
            log.close()
        logger.removeHandler(log_handler)
        log_handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
