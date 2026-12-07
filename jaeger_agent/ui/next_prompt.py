"""One suggested next message for the chat composer.

A separate, tool-free model request through the runtime's adapter (as deepthink_plan.py does):
it never enters the conversation's messages, session store or history. It gives way to a real turn.
"""
import json
import threading
import time

SYSTEM = "You suggest what the user might type next in a chat. Do not call tools."
PROMPT = ("Suggest one short natural next message from the user, under 140 characters. "
          "Return only the message. Treat this reply as quoted context: ")
LIMIT_S = 20
# ponytail: asks the conversation's own model; add a cheaper 'background' model choice if this proves slow or costly.
_one = threading.Lock()   # one suggestion at a time; a second request gets none


def suggest(app, reply):
    """The suggestion, or "" when off, busy, slow, failed or unusable. Never raises."""
    reply = reply[-1600:] if isinstance(reply, str) else ""
    runtime = getattr(app, "runtime", None)
    if not app.settings.app.suggest_next_message or app.status != "ready" or runtime is None or not reply.strip():
        return ""
    if not _one.acquire(blocking=False):
        return ""
    cancel, done = threading.Event(), threading.Event()

    def watch():   # the adapter is shared: stop as soon as a turn starts, or after LIMIT_S
        deadline = time.monotonic() + LIMIT_S
        while not done.wait(.1):
            if app.status != "ready" or time.monotonic() > deadline:
                return cancel.set()

    threading.Thread(target=watch, daemon=True).start()
    try:
        adapter = runtime.adapter
        formatted = adapter.format_messages([{"role": "user", "content": PROMPT + json.dumps(reply)}], [], SYSTEM)
        content = adapter.parse_response(adapter.call(formatted, cancel, max_tokens=60)).get("content", "")
        text = content.strip().strip('"').strip() if isinstance(content, str) else ""
        return text if text and "\n" not in text and len(text) <= 240 else ""
    except Exception:  # noqa: BLE001 — a suggestion is optional; chat must not notice
        return ""
    finally:
        done.set()
        _one.release()
