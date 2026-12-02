"""Adapt the primary Device to the shared screen’s event and command interface."""

import queue
import threading


class DeviceWorker:
    """What the screen's server expects of an agent (send, listen, ready, report), answered by jaeger_agent.body.Device.
    Device events arrive through tell(), called by the launcher’s on_event hook."""

    def __init__(self, device):
        self.device, self.lock, self.listeners = device, threading.Lock(), set()

    @property
    def ready(self):
        return bool(self.device.ready)

    @property
    def report(self):
        return getattr(self.device.host, "report", None) or {}

    @property
    def why(self):
        return getattr(self.device.host, "why", "") or ""

    def send(self, data):
        if not self.ready:
            raise RuntimeError("The agent is still loading")
        if data.get("op") == "text":
            self.device.text(data["text"])
        elif data.get("op") == "interrupt":
            self.device.stop()
        elif data.get("op") == "new_conversation":
            self.device.new_conversation()

    def listen(self):
        q = queue.Queue(maxsize=256)
        with self.lock:
            self.listeners.add(q)
        return q

    def unlisten(self, q):
        with self.lock:
            self.listeners.discard(q)

    def tell(self, event):
        """One Device event for every open screen; PCM stays out (the body’s speaker plays it)."""
        event = {k: v for k, v in event.items() if k != "pcm"}
        with self.lock:
            for q in list(self.listeners):
                if q.full():
                    while not q.empty():
                        q.get_nowait()
                    q.put_nowait(
                        {"event": "status", "text": "Activity skipped: this reader fell behind"}
                    )
                q.put_nowait(event)
