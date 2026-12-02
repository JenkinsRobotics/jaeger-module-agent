"""Mac window preferences, using the existing desktop process and event loop."""

import AppKit


class NativePreferences:
    def __init__(self, window, quick_ask, floating_input):
        self.window = window
        self.shortcuts = {"quick_ask_hotkey": quick_ask, "floating_input_hotkey": floating_input}
        self.previous = {}
        self.monitors = {}

    def apply(self, values):
        if values == self.previous:
            return
        if values.get("show_dock_icon", True) != self.previous.get("show_dock_icon"):
            AppKit.NSApp.setActivationPolicy_(
                AppKit.NSApplicationActivationPolicyRegular
                if values.get("show_dock_icon", True)
                else AppKit.NSApplicationActivationPolicyAccessory
            )
        if values.get("window_on_top", False) != self.previous.get("window_on_top"):
            self.window.on_top = values.get("window_on_top", False)
        for key, callback in self.shortcuts.items():
            hotkey = values.get(key, "off")
            if hotkey != self.previous.get(key):
                self._shortcut(key, hotkey, callback)
        self.previous = dict(values)

    def _shortcut(self, key, hotkey, callback):
        for token in self.monitors.pop(key, ()):
            if token is not None:
                AppKit.NSEvent.removeMonitor_(token)
        if hotkey == "off":
            return
        code = {"ctrl-opt-j": 38, "ctrl-opt-k": 40, "ctrl-opt-space": 49}[hotkey]
        mask = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption
        relevant = mask | AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift

        def matches(event):
            return event.keyCode() == code and event.modifierFlags() & relevant == mask and not event.isARepeat()

        def global_key(event):
            if matches(event):
                callback()

        def local_key(event):
            if matches(event):
                callback()
                return None
            return event

        self.monitors[key] = (
            AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, global_key),
            AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, local_key),
        )
