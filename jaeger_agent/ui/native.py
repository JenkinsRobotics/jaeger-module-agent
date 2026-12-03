"""macOS menu and Dock integration for the Nexus operator UI.

Native chrome only. All agent controls use the same loopback operator API.
"""
import json
import logging
import math
import threading
import webbrowser

import AppKit
import Foundation
import WebKit
import objc
from PyObjCTools import AppHelper

from .desktop import PAGES
from .status_icon import draw_pillbot_status_icon
from .identity import choice, asset_path
from .native_window import present


class AgentMenu(AppKit.NSObject):
    def initWithWindow_client_quit_(self, window, client, quit_app):
        self = objc.super(AgentMenu, self).init()
        self.window, self.client, self.quit_app = window, client, quit_app
        self.state = {"status": "connecting"}
        self.appearance = {}
        self.tasks = []
        self.device = {}
        self.current = {}
        self.needed = ""          # the needs-you sentence already notified, so each is announced once
        self.name = str(getattr(window, "title", "") or "Jaeger Agent")
        self.polling = False
        self.health = {"menu_ready": False, "error": "Waiting for macOS to attach the menu item"}
        from .native_preferences import NativePreferences
        self.preferences = NativePreferences(window, self.quick_ask, self.floating_input)
        self.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        self.item.button().setTarget_(self)
        self.item.button().setAction_("clicked:")
        self.item.button().sendActionOn_(AppKit.NSEventMaskLeftMouseUp | AppKit.NSEventMaskRightMouseUp)
        self.item.button().setToolTip_(self.name)
        self.item.button().setAccessibilityLabel_(self.name + " control center")
        # Stay visible even while the service or telemetry is still connecting.
        icon = AppKit.NSImage.alloc().initWithContentsOfFile_(str(asset_path("legacy", "menu")))
        if icon:
            icon.setSize_((18, 18))
            self.item.button().setImage_(icon)
        self.item.setVisible_(True)
        self.menu = AppKit.NSMenu.alloc().init()
        self.menu.setAutoenablesItems_(False)
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.userContentController().addScriptMessageHandler_name_(self, "jaeger")
        self.web = WebKit.WKWebView.alloc().initWithFrame_configuration_(Foundation.NSMakeRect(0, 0, 370, 570), config)
        self.web.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        self.web.setValue_forKey_(False, "drawsBackground")
        self.web.loadRequest_(Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(client.url + "/?surface=menu")))
        effect = AppKit.NSVisualEffectView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, 370, 570))
        effect.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        effect.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        effect.setState_(AppKit.NSVisualEffectStateActive)
        effect.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        effect.addSubview_(self.web)
        controller = AppKit.NSViewController.alloc().init()
        controller.setView_(effect)
        self.popover = AppKit.NSPopover.alloc().init()
        self.popover.setContentViewController_(controller)
        self.popover.setContentSize_((370, 570))
        self.popover.setBehavior_(AppKit.NSPopoverBehaviorTransient)
        self.previous_delegate = AppKit.NSApp.delegate()
        AppKit.NSApp.setDelegate_(self)
        self.timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(2.5, self, "refresh:", None, True)
        self.refresh_(None)
        return self

    @objc.python_method
    def show(self, page="chat"):
        if page not in PAGES:
            return
        self.popover.performClose_(None)
        present(self.window)
        threading.Thread(target=lambda: self.window.evaluate_js("location.hash = " + json.dumps(page)), daemon=True).start()
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    @objc.python_method
    def quick_ask(self):
        self.popover.performClose_(None)
        present(self.quick_window)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        threading.Thread(target=lambda: self.quick_window.evaluate_js(
            "document.querySelector('textarea[aria-label=\"Message the agent\"]')?.focus()"), daemon=True).start()

    @objc.python_method
    def floating_input(self):
        self.popover.performClose_(None)
        self.floating.show()

    def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, visible):
        self.show()
        return True

    def applicationShouldTerminateAfterLastWindowClosed_(self, sender):
        return False

    def applicationShouldTerminate_(self, sender):
        self.quit_app()
        return AppKit.NSTerminateCancel  # pywebview exits after destroying its window

    def applicationSupportsSecureRestorableState_(self, sender):
        return True

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        # Only our loopback document may ask chrome to navigate. No arbitrary native calls.
        origin = message.frameInfo().securityOrigin()
        if (not message.frameInfo().isMainFrame() or str(origin.protocol()) != "http"
                or str(origin.host()) not in {"127.0.0.1", "localhost"}
                or int(origin.port()) != int(self.client.url.rsplit(":", 1)[1])):
            return
        body = message.body()
        if hasattr(body, "get"):
            if body.get("type") == "resize":
                try:
                    height = float(body.get("height", 570))
                    if math.isfinite(height):
                        width = 320 if self.appearance.get("menu_style") == "compact" else 370
                        self.popover.setContentSize_((width, max(112, min(height, 700))))
                except (TypeError, ValueError):
                    pass
                return
            action = body.get("action")
            if action == "hide":
                self.window.hide()
            elif action == "browser":
                webbrowser.open(self.client.url)
            elif action == "quit":
                self.quit_app()
            elif action == "refresh":
                self.refresh_(None)
                self.web.reload()
            elif action == "quick_ask":
                self.quick_ask()
            elif action == "floating_input":
                self.floating_input()
            if action:
                return
            page = str(body.get("page", ""))
            if page == "rich-tui":
                self.popover.performClose_(None)
                present(self.rich_window)
            else:
                self.show(page)

    def clicked_(self, sender):
        event = AppKit.NSApp.currentEvent()
        right = event.type() == AppKit.NSEventTypeRightMouseUp or event.modifierFlags() & AppKit.NSEventModifierFlagControl
        if right or self.appearance.get("menu_style") == "classic":
            self.build_menu()
            self.item.popUpStatusItemMenu_(self.menu)
        elif self.popover.isShown():
            self.popover.performClose_(None)
        else:
            self.popover.showRelativeToRect_ofView_preferredEdge_(self.item.button().bounds(), self.item.button(), AppKit.NSRectEdgeMinY)

    @objc.python_method
    def build_menu(self):
        self.menu.removeAllItems()
        def add(title, value=None):
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "action:" if value else None, "")
            item.setTarget_(self)
            item.setRepresentedObject_(value)
            item.setEnabled_(value is not None)
            self.menu.addItem_(item)
        add("Open " + self.name, "page:chat")
        add("Quick Ask…", "quick_ask")
        add("Floating Input…", "floating_input")
        add("Rich TUI", "rich-tui")
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add(f"{self.current.get('label') or self.state.get('status', 'offline')} · {self.state.get('queued', 0)} queued")
        if self.needed:
            add("Needs you: " + self.needed[:70], "page:chat")
        add(f"Model: {self.state.get('model') or 'not configured'}")
        for task in self.tasks[:3]:
            add(f"{task['status']} · {task['task'][:60]}", "page:tasks")
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add(f"CPU: {self.device.get('cpu_percent', '—')}% · RAM: {self.device.get('ram_percent', '—')}%")
        for title, page in [("This robot", "device"), ("Tasks & helpers", "tasks"), ("Models", "models"), ("Voice", "voice"), ("Settings", "settings-home"), ("Appearance / compare designs", "appearance")]:
            add(title, "page:" + page)
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add("Start / reload agent", "start")
        add("Stop agent work", "stop")
        add("Quit " + self.name, "quit")

    def action_(self, sender):
        action = str(sender.representedObject())
        if action.startswith("page:"):
            self.show(action.split(":", 1)[1])
        elif action == "rich-tui":
            present(self.rich_window)
            AppKit.NSApp.activateIgnoringOtherApps_(True)
        elif action == "quick_ask":
            self.quick_ask()
        elif action == "floating_input":
            self.floating_input()
        elif action == "quit":
            self.quit_app()
        elif action in {"start", "stop"}:
            def run():
                try:
                    self.client.request("/api/" + action, {})
                except Exception as exc:
                    AppHelper.callAfter(self.show_error, str(exc))
            threading.Thread(target=run, daemon=True).start()

    @objc.python_method
    def show_error(self, message):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(self.name)
        alert.setInformativeText_(message)
        alert.runModal()

    def refresh_(self, timer):
        # pywebview installs its delegate again whenever it creates an output
        # window. Retain the desktop's reopen/quit handlers for the app lifetime.
        if AppKit.NSApp.delegate() != self:
            self.previous_delegate = AppKit.NSApp.delegate()
            AppKit.NSApp.setDelegate_(self)
        button = self.item.button()
        attached = bool(self.item.isVisible() and button and button.window()
                        and button.bounds().size.width > 0 and button.bounds().size.height > 0)
        health = {"menu_ready": attached, "error": "" if attached else "macOS has not attached the menu item"}
        if health != self.health:
            self.health = health
            logging.getLogger("jaeger_agent.desktop").info("Native menu attachment: %s; bounds=%s", health, button.bounds() if button else None)
        if self.polling:
            return
        self.polling = True
        def poll():
            try:
                state = self.client.request("/api/state")
                settings = self.client.request("/api/settings")
                device = self.client.request("/api/device")
                tasks = self.client.request("/api/tasks")
                try:
                    current = self.client.request("/api/work/current")
                except Exception:
                    current = {}    # a robot screen without the operator has no work status
                appearance = settings["appearance"]
                images = {}
                for slot in ("app", "menu"):
                    if choice(appearance[slot + "_icon"], slot)["provider"] == "avatar":
                        try:
                            images[slot] = self.client.icon(slot)
                        except OSError:
                            pass  # Keep the static fallback while the service reconnects.
                AppHelper.callAfter(self.update, state, appearance, device, tasks, images, settings.get("app", {}), current)
            except Exception:
                AppHelper.callAfter(self.update, {"status": "offline"}, self.appearance, {}, [])
        threading.Thread(target=poll, daemon=True).start()

    @objc.python_method
    def update(self, state, appearance, device, tasks, images=None, preferences=None, current=None):
        self.polling = False
        self.state, self.device, self.tasks, self.current = state, device, tasks, current or {}
        if preferences is not None:
            try:
                self.preferences.apply(preferences)
            except Exception:
                import traceback
                traceback.print_exc()
        images = images or {}
        status = state.get("status", "offline")
        def render(slot):
            key = appearance.get(slot + "_icon", "legacy")
            provider = choice(key, slot)["provider"]
            if provider == "pillbot":
                return draw_pillbot_status_icon({"working": "thinking", "starting": "thinking", "stopped": "paused", "error": "alert"}.get(status, status if status == "ready" else "offline"))
            data = images.get(slot)
            icon = AppKit.NSImage.alloc().initWithData_(Foundation.NSData.dataWithBytes_length_(data, len(data))) if data else None
            return icon or AppKit.NSImage.alloc().initWithContentsOfFile_(str(asset_path(key, slot, status)))
        if appearance != self.appearance or "app" in images:
            icon = render("app")
            if icon:
                AppKit.NSApp.setApplicationIconImage_(icon)
        if appearance.get("menu_style") != self.appearance.get("menu_style"):
            compact = appearance.get("menu_style") == "compact"
            self.popover.setContentSize_((320 if compact else 370, 140 if compact else 570))
        self.appearance = appearance
        icon = render("menu")
        if icon:
            icon.setSize_((18, 18))
            self.item.button().setImage_(icon)
        from .menu_label import label
        name = str(state.get("app_name") or self.name)
        if name != self.name:   # renamed in Settings: the window and the menus follow without a restart
            self.name = name
            try:
                self.window.set_title(name)
            except Exception:
                pass
            self.item.button().setAccessibilityLabel_(name + " control center")
        from .menu_attention import announce, draw
        app = preferences if preferences is not None else self.preferences.previous
        text, need, tooltip = label(app.get("menu_text", "status"), self.current, state, device, self.name,
                                    app.get("menu_attention", True))
        draw(self.item.button(), text, bool(need) and app.get("menu_attention", True))
        self.item.button().setToolTip_(tooltip)
        if need != self.needed and need and app.get("notify_attention", True):
            announce(self.name, need)
        self.needed = need


def install(window, client, quit_app, rich_window, quick_window, floating_window):
    menu = AgentMenu.alloc().initWithWindow_client_quit_(window, client, quit_app)
    menu.rich_window = rich_window
    menu.quick_window = quick_window
    from .native_floating import FloatingInput
    menu.floating = FloatingInput(floating_window)
    return menu
