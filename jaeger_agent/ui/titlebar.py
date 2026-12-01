"""macOS: let a window's page draw under its title bar, so the page's header sits beside the close, minimise and zoom buttons."""
QUERY = "titlebar=inset"      # in the page's address: the page then leaves room for the window's buttons


def draw_under(window):
    """Call on the main thread once the window exists. The page drags the window by its `.pywebview-drag-region`."""
    import AppKit
    ns = window.native
    ns.setStyleMask_(ns.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    ns.setTitlebarAppearsTransparent_(True)
    ns.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    bar = ns.contentView().superview().subviews().lastObject()     # pywebview paints the title bar's background; clear it
    if bar is not None and bar.respondsToSelector_("setBackgroundColor:"):
        bar.setBackgroundColor_(AppKit.NSColor.clearColor())
