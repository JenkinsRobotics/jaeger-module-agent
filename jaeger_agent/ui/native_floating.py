"""Native presentation for the optional floating input; no agent execution."""
import math
import threading

import AppKit

from .native_window import present


class FloatingInput:
    def __init__(self, window):
        self.window = window

    def show(self):
        present(self.window)
        native = self.window.native
        if native is not None:
            area = native.screen().visibleFrame()
            width = min(720, area.size.width - 32)
            height = min(native.frame().size.height, area.size.height - 48)
            native.setFrame_display_(AppKit.NSMakeRect(
                area.origin.x + (area.size.width - width) / 2,
                area.origin.y + min(100, (area.size.height - height) / 2), width, height), True)
            native.setHasShadow_(True)
            native.contentView().setWantsLayer_(True)
            native.contentView().layer().setCornerRadius_(16)
            native.contentView().layer().setMasksToBounds_(True)
        threading.Thread(target=lambda: self.window.evaluate_js(
            "window.dispatchEvent(new Event('jaeger-floating-show'));"
            "document.querySelector('textarea')?.focus()"), daemon=True).start()

    def hide(self):
        # A hidden webview stays mounted. Release any dictation owned by this input.
        threading.Thread(target=lambda: self.window.evaluate_js(
            "window.dispatchEvent(new Event('jaeger-floating-hide'))"), daemon=True).start()
        self.window.hide()  # Retain the unsent draft for the next invocation.

    def resize(self, height):
        if isinstance(height, bool) or not isinstance(height, (float, int)) or not math.isfinite(height):
            return
        native = self.window.native
        if native is None:
            return
        area, frame = native.screen().visibleFrame(), native.frame()
        height = min(max(132, height), 620, area.size.height - 48)
        if abs(frame.size.height - height) < 2:
            return
        # Expand upward and return to the same bottom offset when controls close.
        y = area.origin.y + min(100, (area.size.height - height) / 2)
        native.setFrame_display_(AppKit.NSMakeRect(frame.origin.x, y, frame.size.width, height), True)
