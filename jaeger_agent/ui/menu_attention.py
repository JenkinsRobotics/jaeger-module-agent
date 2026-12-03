"""How the menu bar item asks for a person: its text in the attention colour, and one macOS notification."""
import subprocess

import AppKit
import Foundation


def draw(button, text, attention):
    font = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(11, AppKit.NSFontWeightSemibold if attention else AppKit.NSFontWeightMedium)
    attributes = {AppKit.NSFontAttributeName: font}
    if attention:
        attributes[AppKit.NSForegroundColorAttributeName] = AppKit.NSColor.systemOrangeColor()
    button.setAttributedTitle_(Foundation.NSAttributedString.alloc().initWithString_attributes_((" " + text) if text else "", attributes))


def announce(name, sentence):
    """One banner. osascript, because an unbundled Python process has no notification centre of its own."""
    def quote(words):
        return '"' + str(words).replace('\\', '\\\\').replace('"', '\\"') + '"'
    try:
        subprocess.Popen(["osascript", "-e", f"display notification {quote(sentence)} with title {quote(name + ' needs you')}"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # the menu bar text still says so
