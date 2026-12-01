"""The hardware output: the avatar's stream, converted for the panel, as a stream of its own.

    hardware = Hardware(lambda: avatar_body.channel, lambda: Calibration(**settings["panel"]))
    for wire in hardware.read(): ...     # wire frames (8-byte header, then the panel's bytes), as the engine's streams are

A display driver reads this (GET /hardware/stream) and lights its panel; the Outputs page shows the same bytes. It
reads the avatar only: virtual players are other bodies and never arrive here. The conversion and the drivers are
the hardware module's (jaeger-module-hardware, jaeger_hardware.display); this only says which stream is the avatar's.
"""

try:
    from jaeger_hardware.display import panel_stream, Calibration
except ImportError:
    panel_stream = Calibration = None


class Hardware:
    def __init__(self, channel, calibration):
        """channel: () -> the avatar's Channel, or None when the avatar has no stream. calibration: () -> Calibration."""
        self._channel, self._calibration = channel, calibration

    @property
    def available(self):
        return panel_stream is not None and self._channel() is not None

    def read(self):
        if panel_stream is None:
            return iter(())
        channel = self._channel()
        return (
            panel_stream(channel.read(), lambda: self._converted())
            if channel is not None
            else iter(())
        )

    def _converted(self):
        values = self._calibration()
        return Calibration(**values) if isinstance(values, dict) else values
