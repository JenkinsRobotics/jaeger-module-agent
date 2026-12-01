"""Mochi's window (interfaces/screen): the chat and side panel copied from Jaeger Agent Omni's UI, with Mochi's face
on the stage. The chat reaches the agent through Mochi's Device."""

import json
import urllib.request

import pytest

from jaeger_agent.ui.worker import DeviceWorker
from .support import Screen


class FakeDevice:
    """Stands in for jaeger_agent.body.Device: keeps what it was asked."""

    def __init__(self):
        self.ready, self.said, self.stopped = True, [], 0
        self.host = type(
            "H",
            (),
            {
                "report": {
                    "agent": {"model": "gemma"},
                    "voice": {"model": "af_heart"},
                    "hearing": {"model": "whisper"},
                },
                "why": "",
            },
        )()

    def text(self, words):
        self.said.append(words)

    def stop(self):
        self.stopped += 1


def test_typed_words_and_stop_reach_the_device():
    d = FakeDevice()
    w = DeviceWorker(d)
    w.send({"op": "text", "text": "Hi Mochi"})
    w.send({"op": "interrupt"})
    assert d.said == ["Hi Mochi"] and d.stopped == 1


def test_nothing_is_sent_while_the_agent_loads():
    d = FakeDevice()
    d.ready = False
    with pytest.raises(RuntimeError):
        DeviceWorker(d).send({"op": "text", "text": "Hi"})


def test_events_reach_every_listener_without_the_sound():
    w = DeviceWorker(FakeDevice())
    q = w.listen()
    w.tell({"event": "audio", "text": "Hello.", "pcm": "AAAA", "rate": 24000})
    assert q.get_nowait() == {
        "event": "audio",
        "text": "Hello.",
        "rate": 24000,
    }  # Mochi's own speaker plays it
    w.unlisten(q)
    w.tell({"event": "done"})
    assert q.empty()


def test_the_screen_shows_mochis_face_on_the_stage_and_reports_the_agent():
    s = Screen(
        DeviceWorker(FakeDevice()),
        {"name": "Mochi", "stage": "http://127.0.0.1:1/index.html?token=x", "voice": False},
    ).start()
    try:
        cfg = json.load(urllib.request.urlopen(s.url + "ui/config"))
        assert (cfg["stage"], cfg["voice"]) == ("http://127.0.0.1:1/index.html?token=x", False)
        h = json.load(urllib.request.urlopen(s.url + "health"))
        assert h["ready"] and h["brain"].endswith("gemma") and h["voice"] == "af_heart"
    finally:
        s.stop()
