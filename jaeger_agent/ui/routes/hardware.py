"""GET /hardware/stream: the avatar's stream converted for the panel (../hardware.py), as wire frames."""

from ..replies import Stream


def answer(app, method, path, body):
    if path != "/hardware/stream" or method != "GET":
        return None
    if not app.hardware.available:
        return 404, {
            "error": "Hardware output needs the hardware module and a pack avatar with a stream."
        }
    return 200, Stream(app.hardware.read())
