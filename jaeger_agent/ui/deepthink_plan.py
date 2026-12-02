"""Adapt the staged runner's planning call to the public provider contract."""

from threading import Timer
from types import SimpleNamespace


class Planner:
    def __init__(self, runtime, cancel):
        self.runtime, self.cancel = runtime, cancel

    def chat(self, messages, **options):
        adapter = self.runtime.adapter
        formatted = adapter.format_messages(
            messages, [], "Write a short execution checklist. Do not call tools."
        )
        timeout = min(self.runtime.config.turn_timeout_s or 120, 120)
        timer = Timer(timeout, self.cancel.set)
        timer.daemon = True
        timer.start()
        try:
            raw = adapter.call(formatted, self.cancel, **options)
            parsed = adapter.parse_response(raw)
            content = parsed.get("content", "")
            return SimpleNamespace(text=content if isinstance(content, str) else "")
        finally:
            timer.cancel()
