"""Main-thread macOS window activation, independent of agent execution."""


def present(window):
    """Bring a window onto the display where the user invoked the app."""
    import AppKit
    native = window.native
    if native is None:
        window.show()
        return
    app = AppKit.NSApplication.sharedApplication()
    point = AppKit.NSEvent.mouseLocation()
    screens = AppKit.NSScreen.screens()
    screen = next((s for s in screens if AppKit.NSPointInRect(point, s.frame())), screens[0])
    area, frame = screen.visibleFrame(), native.frame()
    if native.screen() != screen or not AppKit.NSContainsRect(area, frame):
        width, height = min(frame.size.width, area.size.width), min(frame.size.height, area.size.height)
        native.setFrame_display_(AppKit.NSMakeRect(
            area.origin.x + (area.size.width - width) / 2,
            area.origin.y + (area.size.height - height) / 2, width, height), True)
    app.unhide_(None)
    if native.isMiniaturized():
        native.deminiaturize_(None)
    native.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
