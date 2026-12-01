"""macOS: let a window's page draw under its title bar, so the page's header sits beside the close, minimise and zoom buttons."""
QUERY = "titlebar=inset"      # in the page's address: the page then leaves room for the window's buttons


def draw_under(window):
    """Call on the main thread once the window exists. The page drags the window by its `.pywebview-drag-region`."""
    import AppKit
    ns = window.native
    ns.setStyleMask_(ns.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    ns.setTitlebarAppearsTransparent_(True)
    ns.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    # An empty compact toolbar makes the bar 38pt tall with the window's buttons centred in it (BAR in the shell's CSS).
    toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_("jaeger-agent-header")
    toolbar.setShowsBaselineSeparator_(False)
    ns.setToolbar_(toolbar)
    ns.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnifiedCompact)
    bar = ns.contentView().superview().subviews().lastObject()     # pywebview paints the title bar's background; clear it
    if bar is not None and bar.respondsToSelector_("setBackgroundColor:"):
        bar.setBackgroundColor_(AppKit.NSColor.clearColor())
