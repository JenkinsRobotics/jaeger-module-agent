"""The agent: what the chat and the status line use.

GET  /ui/config          the screen's own configuration (name, stage address, suggestions)
GET  /health             {ready, brain, voice, hearing, why}
GET  /agent/events       everything the agent does from now on, as server-sent events
POST /agent/text {text}  typed words
POST /agent/interrupt    stop what she is saying
"""

import json
import queue

from ..replies import Stream

KEEP = 15  # seconds between keep-alives on the event stream
LONGEST = 4000  # characters of typed words taken in one message


def health(app):
    worker, report = app.worker, app.worker.report or {}
    part = lambda name: (report.get(name) or {}).get("model")  # noqa: E731
    return {
        "ready": bool(worker.ready),
        "brain": f"Jaeger Agent · {part('agent')}" if worker.ready else "Loading…",
        "voice": part("voice"),
        "hearing": part("hearing"),
        "why": worker.why,
    }


def events(worker):
    """The agent's events as server-sent lines, with a keep-alive in every silence, until the worker stops or the page leaves."""
    q = worker.listen()
    try:
        while True:
            try:
                event = q.get(timeout=KEEP)
            except queue.Empty:
                yield b": keep\n\n"
                continue
            if event is None:
                return
            yield b"data: " + json.dumps(event).encode() + b"\n\n"
    finally:
        worker.unlisten(q)


def answer(app, method, path, body):
    if method == "GET":
        if path == "/ui/config":
            return 200, app.config
        if path == "/health":
            return 200, health(app)
        if path == "/agent/events":
            return 200, Stream(events(app.worker), "text/event-stream")
        return None
    if path not in ("/agent/text", "/agent/interrupt", "/agent/new"):
        return None
    if path == "/agent/new" and not app.config.get("new_conversation"):
        return 400, {"error": "This body host does not support conversation switching"}
    try:
        app.worker.send(
            {"op": "text", "text": str(body.get("text", ""))[:LONGEST]}
            if path == "/agent/text"
            else {"op": "new_conversation" if path == "/agent/new" else "interrupt"}
        )
    except RuntimeError as exc:
        return 503, {"error": str(exc)}
    return 200, {}
