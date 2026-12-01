"""Mac window preferences, using the existing desktop process and event loop."""

import AppKit


class NativePreferences:
    def __init__(self, window, quick_ask):
        self.window, self.quick_ask = window, quick_ask
        self.previous = {}
        self.global_monitor = self.local_monitor = None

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
        hotkey = values.get("quick_ask_hotkey", "off")
        if hotkey != self.previous.get("quick_ask_hotkey"):
            for token in (self.global_monitor, self.local_monitor):
                if token is not None:
                    AppKit.NSEvent.removeMonitor_(token)
            self.global_monitor = self.local_monitor = None
            if hotkey != "off":
                code = {"ctrl-opt-j": 38, "ctrl-opt-k": 40, "ctrl-opt-space": 49}[hotkey]
                mask = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption
                relevant = (
                    mask | AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift
                )

                def matches(event):
                    return (
                        event.keyCode() == code
                        and event.modifierFlags() & relevant == mask
                        and not event.isARepeat()
                    )

                def global_key(event):
                    if matches(event):
                        self.quick_ask()

                def local_key(event):
                    if matches(event):
                        self.quick_ask()
                        return None
                    return event

                self.global_monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                    AppKit.NSEventMaskKeyDown, global_key
                )
                self.local_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                    AppKit.NSEventMaskKeyDown, local_key
                )
        self.previous = dict(values)
