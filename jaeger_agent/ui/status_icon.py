# Copyright Jenkins Robotics. Apache-2.0; see LICENSE.
# Pill-Bot icon from JaegerAI v1.0.5 (62e524d), Nexus menubar_popover.py.
# Kept separate from the application and its robot runtime.
def draw_pillbot_status_icon(state: str = 'ready'):
    """Draw a crisp 18x18pt Retina CoreGraphics vector Pill-Bot template icon for the macOS menu bar.

    States:
      - ``ready``:    sculpted Pill-Bot capsule with vertical pill eyes & subtle smile
      - ``thinking``: Pill-Bot with focused eyes + rising thought dots above the dome
      - ``paused``:   calm closed sleeping-arc eyes inside the capsule
      - ``offline``:  hollow capsule outline with neutral dash eyes
      - ``alert``:    Pill-Bot capsule with a top-right alert dot
    """
    import AppKit
    import Foundation

    size = Foundation.NSMakeSize(18.0, 18.0)
    img = AppKit.NSImage.alloc().initWithSize_(size)
    img.lockFocus()
    try:
        ctx = AppKit.NSGraphicsContext.currentContext()
        if ctx is not None:
            ctx.setShouldAntialias_(True)

        black = AppKit.NSColor.blackColor()

        # Capsule body geometry (centered, slight extra top headroom when thinking dots show)
        w = 11.4
        h = 13.8 if state != 'thinking' else 12.2
        x = (18.0 - w) * 0.5
        y = 1.6 if state == 'thinking' else (18.0 - h) * 0.5
        r = w * 0.48
        body_rect = Foundation.NSMakeRect(x, y, w, h)
        body = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(body_rect, r, r)

        if state == 'offline':
            black.setStroke()
            body.setLineWidth_(1.5)
            body.stroke()
            # Flat dash eyes inside hollow outline
            black.setFill()
            for ex in (x + w * 0.30, x + w * 0.70):
                dash = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    Foundation.NSMakeRect(ex - 1.35, y + h * 0.52, 2.7, 1.3), 0.6, 0.6
                )
                dash.fill()
        else:
            black.setFill()
            body.fill()

            # Cut out minimalist Pill-Bot facial features cleanly using DestinationOut (Apple SF Symbol style)
            if ctx is not None:
                ctx.saveGraphicsState()
                ctx.setCompositingOperation_(AppKit.NSCompositingOperationDestinationOut)
            AppKit.NSColor.blackColor().setFill()
            AppKit.NSColor.blackColor().setStroke()

            eye_y = y + h * 0.50
            left_x = x + w * 0.31
            right_x = x + w * 0.69

            if state == 'paused':
                # Closed calm sleeping arcs
                for ex in (left_x, right_x):
                    arc = AppKit.NSBezierPath.bezierPath()
                    arc.setLineWidth_(1.35)
                    arc.setLineCapStyle_(AppKit.NSLineCapStyleRound)
                    arc.moveToPoint_(Foundation.NSMakePoint(ex - 1.5, eye_y + 0.6))
                    arc.curveToPoint_controlPoint1_controlPoint2_(
                        Foundation.NSMakePoint(ex + 1.5, eye_y + 0.6),
                        Foundation.NSMakePoint(ex - 0.6, eye_y - 0.8),
                        Foundation.NSMakePoint(ex + 0.6, eye_y - 0.8),
                    )
                    arc.stroke()
            else:
                # Iconic vertical rounded-pill eyes
                eye_w = 1.85
                eye_h = 3.25 if state != 'thinking' else 2.85
                for ex in (left_x, right_x):
                    erect = Foundation.NSMakeRect(ex - eye_w * 0.5, eye_y - eye_h * 0.35, eye_w, eye_h)
                    epath = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(erect, eye_w * 0.5, eye_w * 0.5)
                    epath.fill()

                # Expressive minimalist mouth cutout
                mouth = AppKit.NSBezierPath.bezierPath()
                mouth.setLineWidth_(1.25)
                mouth.setLineCapStyle_(AppKit.NSLineCapStyleRound)
                my = y + h * 0.28
                if state == 'thinking':
                    # Subtle focused short dash mouth
                    mouth.moveToPoint_(Foundation.NSMakePoint(x + w * 0.40, my))
                    mouth.lineToPoint_(Foundation.NSMakePoint(x + w * 0.60, my))
                else:
                    # Subtle friendly u-smile
                    mouth.moveToPoint_(Foundation.NSMakePoint(x + w * 0.36, my + 0.55))
                    mouth.curveToPoint_controlPoint1_controlPoint2_(
                        Foundation.NSMakePoint(x + w * 0.64, my + 0.55),
                        Foundation.NSMakePoint(x + w * 0.44, my - 0.55),
                        Foundation.NSMakePoint(x + w * 0.56, my - 0.55),
                    )
                mouth.stroke()

            if ctx is not None:
                ctx.restoreGraphicsState()

            # Dynamic state ornaments above the capsule dome
            black.setFill()
            if state == 'thinking':
                for dx, dy, rad in ((5.8, 15.6, 1.05), (9.0, 16.4, 1.25), (12.2, 15.6, 1.05)):
                    dot = AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                        Foundation.NSMakeRect(dx - rad, dy - rad, rad * 2, rad * 2)
                    )
                    dot.fill()
            elif state == 'alert':
                # Crisp status indicator dot at top-right with halo cutout
                if ctx is not None:
                    ctx.saveGraphicsState()
                    ctx.setCompositingOperation_(AppKit.NSCompositingOperationDestinationOut)
                    halo = AppKit.NSBezierPath.bezierPathWithOvalInRect_(Foundation.NSMakeRect(12.2, 12.2, 5.2, 5.2))
                    halo.fill()
                    ctx.restoreGraphicsState()
                dot = AppKit.NSBezierPath.bezierPathWithOvalInRect_(Foundation.NSMakeRect(13.1, 13.1, 3.4, 3.4))
                dot.fill()
    finally:
        img.unlockFocus()
    img.setTemplate_(True)
    return img

