"""macOS menu and Dock integration for the Nexus operator UI.

Native chrome only. All agent controls use the same loopback operator API.
"""
import json
from pathlib import Path
import threading

import AppKit
import Foundation
import WebKit
import objc
from PyObjCTools import AppHelper

from .desktop import PAGES
from .status_icon import draw_pillbot_status_icon

ASSETS = Path(__file__).parent / "static/identity"


class AgentMenu(AppKit.NSObject):
    def initWithWindow_client_quit_(self, window, client, quit_app):
        self = objc.super(AgentMenu, self).init()
        self.window, self.client, self.quit_app = window, client, quit_app
        self.state = {"status": "connecting"}
        self.appearance = {}
        self.tasks = []
        self.device = {}
        self.polling = False
        self.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        self.item.button().setTarget_(self)
        self.item.button().setAction_("clicked:")
        self.item.button().sendActionOn_(AppKit.NSEventMaskLeftMouseUp | AppKit.NSEventMaskRightMouseUp)
        self.item.button().setToolTip_("Jaeger Agent")
        self.menu = AppKit.NSMenu.alloc().init()
        self.menu.setAutoenablesItems_(False)
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.userContentController().addScriptMessageHandler_name_(self, "jaeger")
        self.web = WebKit.WKWebView.alloc().initWithFrame_configuration_(Foundation.NSMakeRect(0, 0, 370, 570), config)
        self.web.loadRequest_(Foundation.NSURLRequest.requestWithURL_(Foundation.NSURL.URLWithString_(client.url + "/?surface=menu")))
        controller = AppKit.NSViewController.alloc().init()
        controller.setView_(self.web)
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
        self.window.show()
        threading.Thread(target=lambda: self.window.evaluate_js("location.hash = " + json.dumps(page)), daemon=True).start()
        AppKit.NSApp.activateIgnoringOtherApps_(True)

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
        if str(origin.host()) not in {"127.0.0.1", "localhost"} or int(origin.port()) != int(self.client.url.rsplit(":", 1)[1]):
            return
        body = message.body()
        if hasattr(body, "get"):
            page = str(body.get("page", ""))
            if page == "rich-tui":
                self.popover.performClose_(None)
                self.rich_window.show()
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
        add("Open Jaeger Agent", "page:chat")
        add("Quick Ask…", "page:chat")
        add("Rich TUI", "rich-tui")
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add(f"Agent: {self.state.get('status', 'offline')} · {self.state.get('queued', 0)} queued")
        add(f"Model: {self.state.get('model') or 'not configured'}")
        for task in self.tasks[:3]:
            add(f"{task['status']} · {task['task'][:60]}", "page:tasks")
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add(f"CPU: {self.device.get('cpu_percent', '—')}% · RAM: {self.device.get('ram_percent', '—')}%")
        for title, page in [("This robot", "device"), ("Tasks & helpers", "tasks"), ("Models", "models"), ("Voice", "voice"), ("Settings", "settings"), ("Appearance / compare designs", "appearance")]:
            add(title, "page:" + page)
        self.menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add("Start / reload agent", "start")
        add("Stop agent work", "stop")
        add("Quit Jaeger Agent", "quit")

    def action_(self, sender):
        action = str(sender.representedObject())
        if action.startswith("page:"):
            self.show(action.split(":", 1)[1])
        elif action == "rich-tui":
            self.rich_window.show()
            AppKit.NSApp.activateIgnoringOtherApps_(True)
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
        alert.setMessageText_("Jaeger Agent")
        alert.setInformativeText_(message)
        alert.runModal()

    def refresh_(self, timer):
        if self.polling:
            return
        self.polling = True
        def poll():
            try:
                state = self.client.request("/api/state")
                settings = self.client.request("/api/settings")
                device = self.client.request("/api/device")
                tasks = self.client.request("/api/tasks")
                AppHelper.callAfter(self.update, state, settings["appearance"], device, tasks)
            except Exception:
                AppHelper.callAfter(self.update, {"status": "offline"}, self.appearance, {}, [])
        threading.Thread(target=poll, daemon=True).start()

    @objc.python_method
    def update(self, state, appearance, device, tasks):
        self.polling = False
        self.state, self.device, self.tasks = state, device, tasks
        if appearance != self.appearance:
            icon = AppKit.NSImage.alloc().initWithContentsOfFile_(str(ASSETS / (appearance.get("app_icon", "legacy") + "-app.png")))
            if icon:
                AppKit.NSApp.setApplicationIconImage_(icon)
        self.appearance = appearance
        status = state.get("status", "offline")
        if appearance.get("menu_icon") == "pillbot":
            icon = draw_pillbot_status_icon({"working": "thinking", "starting": "thinking", "stopped": "paused", "error": "alert"}.get(status, status if status == "ready" else "offline"))
        else:
            name = "legacy-menu.png" if status in {"ready", "working", "starting"} else "legacy-menu-off.png"
            icon = AppKit.NSImage.alloc().initWithContentsOfFile_(str(ASSETS / name))
            icon.setSize_((18, 18))
        self.item.button().setImage_(icon)
        self.item.button().setTitle_(" ·" if status == "working" else "")
        self.item.button().setToolTip_(f"Jaeger Agent · {status}")


def install(window, client, quit_app, rich_window):
    menu = AgentMenu.alloc().initWithWindow_client_quit_(window, client, quit_app)
    menu.rich_window = rich_window
    return menu
