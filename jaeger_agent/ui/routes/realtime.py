"""The live conversation, for an app or a body that follows it (docs/realtime_contract.md).

    GET  /api/capabilities        the contract's version and which of its parts this build has
    GET  /api/realtime/events     the conversation as server-sent events, every time on the audio clock
    GET  /api/realtime/playback   where in the utterance the speaker is now
    GET  /api/realtime/metrics    each turn's figures: first sound, interruption, turns let go
    GET  /api/realtime/audio      the audio tap: all the agent says, as frames of sound on the same clock
    POST /api/speak {text} | {audio, rate, marks?, cues?, text?}   say or play it through the agent's mouth
    GET  /api/audio/modes         the listening modes: which is on, which can run here, and why not
    POST /api/audio/modes {mode}  change it (the voice engine starts again; GET says how far it is)
    GET  /api/avatar/stream       the avatar's picture as it is drawn, each frame stamped on the audio clock
                                  (RGB24 frames; ?format=mjpeg for a motion JPEG an <img> can show)

See routes/__init__.py for the contract of a route.
"""

import base64
import importlib.util
import json
import time

from ...core.timeline import CONTRACT, now_ms
from ..replies import Stream

LIMITS = {"/api/speak": 16_000_000}       # about four minutes of 24 kHz sound, as base64
_NEEDS = {"plain": ("sounddevice",), "structured": ("sounddevice",),
          "quasi": ("sounddevice", "pyaec", "scipy"), "full": ("sounddevice", "pyaec", "scipy")}
_INSTALL = {"sounddevice": "jaeger-agent[multimodal]", "scipy": "jaeger-agent[multimodal]",
            "pyaec": "jaeger-agent[multimodal-duplex]"}
_CUE_KEYS = {"emotion", "action", "look", "hold"}    # what a cue may ask of the body: its avatar tool's words


def _missing(name):
    try:
        return importlib.util.find_spec(name) is None
    except (ImportError, ValueError):
        return True


def modes(operator):
    voice, engine = operator.settings.voice, operator.engine
    rows = []
    supported=getattr(engine,'supported_audio_modes',None)
    active=getattr(engine,'audio_mode',voice.audio_mode) if supported else voice.audio_mode
    for name, needs in _NEEDS.items():
        missing = [need for need in needs if _missing(need)]
        unavailable=supported is not None and name not in supported
        rows.append({"name": name, "active": name == active, "ready": not missing and not unavailable,
                     "why": "This engine keeps full duplex active; use its interruption controls" if unavailable else
                     "; ".join(f"{need} is not installed (install {_INSTALL[need]})" for need in missing)})
    return {"v": CONTRACT, "active": active, "running": getattr(engine, "audio_mode", None),
            "voice_enabled": voice.enabled, "status": operator.status,
            "progress": operator.progress if operator.status == "starting" else "", "modes": rows}


def capabilities(operator):
    from ... import __version__
    from ...core.parts import providers
    voice = operator.settings.voice
    return {
        "contract": CONTRACT, "agent": __version__,
        # Each is a part of the contract this build has. A part that is missing is left out, never false.
        "features": {
            "duplex_controls": callable(getattr(operator.engine, "configure_duplex", None)),
            "events": "/api/realtime/events", "playback": "/api/realtime/playback", "metrics": "/api/realtime/metrics",
            "audio_tap": "/api/realtime/audio", "speak": "/api/speak", "audio_modes": "/api/audio/modes",
            "avatar_stream": "/api/avatar/stream",
            "avatar_stream_formats": ["rgb"] + ([] if _missing("PIL") else ["mjpeg"]), "marks": True, "expression_cues": True, "feeling": True,
            "voice_providers": True, "voice_hot_swap": True, "resampling": True,
            "outputs": ["device", "stream", "none"], "ui_folder": True, "app_routes": True, "route_limits": True,
            "avatar_size": True, "desktop_join": True,
        },
        # What is set now.
        "now": {"voice_engine": operator.engine is not None, "audio_mode": voice.audio_mode, "output": voice.output,
                "voice": voice.voice, "expression_cues": voice.expression_cues,
                "voice_providers": list(getattr(operator.engine, "voice_providers", providers("tts")))},
    }


def _playback(operator):
    engine = operator.engine
    if engine is not None:
        return engine.timeline.playback()
    return {"v": CONTRACT, "t_ms": now_ms(), "state": "off", "speaking": False, "utterance": None,
            "position_ms": None, "rate": None, "latency_ms": operator.settings.voice.output_latency_ms}


def _clip(body):
    """A posted sound, checked: {audio: base64 of signed 16-bit little-endian mono, rate, marks?, cues?, text?}."""
    import numpy as np
    rate, marks, cues, text = body.get("rate"), body.get("marks") or [], body.get("cues") or [], body.get("text") or ""
    if not isinstance(rate, int) or isinstance(rate, bool) or not 8000 <= rate <= 96000:
        raise ValueError("rate is the sound's sample rate, 8000 to 96000")
    try:
        raw = base64.b64decode(body["audio"], validate=True)
    except (TypeError, ValueError):
        raise ValueError("audio is base64 of signed 16-bit little-endian mono sound") from None
    if not raw or len(raw) % 2:
        raise ValueError("audio is base64 of signed 16-bit little-endian mono sound")
    if not isinstance(text, str) or len(text) > 16000:
        raise ValueError("text is what the sound says, up to 16000 characters")
    seconds = len(raw) / 2 / rate

    def moment(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= seconds

    if not isinstance(marks, list) or not all(
            isinstance(m, list) and len(m) == 3 and moment(m[0]) and moment(m[1]) and isinstance(m[2], str) for m in marks):
        raise ValueError("marks are [start_s, end_s, kind], inside the sound")
    if not isinstance(cues, list) or not all(
            isinstance(c, dict) and moment(c.get("at")) and isinstance(c.get("call"), dict) and c["call"]
            and set(c["call"]) <= _CUE_KEYS for c in cues):
        raise ValueError("cues are {at: seconds, call: {emotion | action | look: name}}, inside the sound")
    return dict(sound=np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768, rate=rate, marks=marks,
                cues=[{"at": c["at"], "call": c["call"]} for c in cues], text=text)


def _pictures(operator, mjpeg):
    """The avatar's frames as they are drawn: each a tap frame (core/timeline.frame: a JSON header, then RGB24), or
    with ``mjpeg`` a part of a motion JPEG. A still picture is sent again each second, so a reader who left is noticed."""
    view, seen, sent = operator.avatar, None, 0.0
    while not operator.closed:
        picture = view.latest_frame
        if picture is not None and (picture is not seen or time.monotonic() - sent >= 1):
            width, height, _, rgb = picture
            if width > 0 and height > 0 and len(rgb) == width * height * 3:    # not the 0x0 heartbeat before the first picture
                seen, sent = picture, time.monotonic()
                if mjpeg:
                    from io import BytesIO
                    from PIL import Image
                    out = BytesIO()
                    Image.frombytes("RGB", (width, height), bytes(rgb)).save(out, "JPEG", quality=85)
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\nX-Timestamp: %.1f\r\n\r\n"
                           % (out.tell(), view.latest_at) + out.getvalue() + b"\r\n")
                else:
                    head = json.dumps({"type": "frame", "t_ms": view.latest_at, "width": width, "height": height,
                                       "bytes": len(rgb)}).encode()
                    yield len(head).to_bytes(4, "big") + head + bytes(rgb)
        time.sleep(1 / view.settings.fps)


def answer(app, method, path, body):
    operator = getattr(app, "operator", None)
    if operator is None:
        return None
    if method == "GET":
        if path == "/api/capabilities":
            return 200, capabilities(operator)
        if path == "/api/realtime/events":
            hello = f"data: {json.dumps({'type': 'hello', 'contract': CONTRACT, **_playback(operator)})}\n\n".encode()
            return 200, Stream(operator.realtime.read(hello), "text/event-stream")
        if path == "/api/realtime/playback":
            return 200, _playback(operator)
        if path == "/api/realtime/metrics":
            engine = operator.engine
            return 200, engine.timeline.metrics() if engine is not None else {
                "v": CONTRACT, "turns": [], "dropped": 0, "cancelled": 0, "interrupted": 0}
        if path == "/api/realtime/audio":
            return 200, Stream(operator.tap.read(), "application/octet-stream")
        if path == "/api/audio/duplex":
            status=getattr(operator.engine,"duplex_status",None)
            return 200, status() if callable(status) else {"supported":False}
        if path == "/api/audio/modes":
            return 200, modes(operator)
        if path == "/api/avatar/stream":
            operator.avatar.snapshot()           # the avatar is opened by whoever first asks for it
            if not hasattr(operator.avatar.body, "frames"):
                return 404, {"error": operator.avatar.error or "This avatar has no picture stream"}
            if body["?"].get("format") != "mjpeg":
                return 200, Stream(_pictures(operator, False), "application/octet-stream")
            if _missing("PIL"):
                return 404, {"error": "Motion JPEG needs Pillow, which is not installed; the default format needs nothing"}
            return 200, Stream(_pictures(operator, True), "multipart/x-mixed-replace; boundary=frame")
    if method == "POST":
        if path == "/api/speak":
            if "audio" in body:
                return 200, operator.play(**_clip(body))
            return 200, operator.read_aloud(body.get("text"))
        if path == "/api/audio/modes":
            mode = body.get("mode")
            row = next((row for row in modes(operator)["modes"] if row["name"] == mode), None)
            if row is None:
                raise ValueError("mode is plain, structured, quasi or full")
            if not row["ready"]:                 # refused here, not after the engine was taken down to try it
                return 409, {"error": f"{mode} cannot run on this machine: {row['why']}"}
            from .. import preferences
            restarted = not row["active"] and preferences.patch(
                operator, {"changes": {"voice": {"audio_mode": mode}}})["restarted"]
            return 200, {**modes(operator), "restarted": restarted}
    return None
