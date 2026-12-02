"""Display windows are opened once per display, forgotten when closed, and refuse odd names."""

import pytest

from jaeger_agent.ui.display_windows import DisplayWindows


class Event:
    def __init__(self):
        self.calls = []

    def __iadd__(self, call):
        self.calls.append(call)
        return self


class Window:
    def __init__(self, title, url, **options):
        self.title, self.url, self.options = title, url, options
        self.events = type("Events", (), {"closed": Event()})()
        self.shown = self.destroyed = 0

    def show(self):
        self.shown += 1

    def destroy(self):
        self.destroyed += 1


def test_open_once_then_close():
    made = []
    displays = DisplayWindows(lambda *a, **k: made.append(Window(*a, **k)) or made[-1], "http://127.0.0.1:1")
    assert displays.open("d1", "  Desk  ", 5000) and displays.open("d1", "Desk", 512)
    assert len(made) == 1 and made[0].shown == 1 and made[0].title == "Desk"
    assert made[0].url == "http://127.0.0.1:1/?surface=display&id=d1" and made[0].options["width"] == 1024
    assert displays.open_ids() == ["d1"]
    made[0].events.closed.calls[0]()  # the person closed the window
    assert displays.open_ids() == [] and not displays.close("d1")
    displays.open("d2", None, 256)
    displays.close_all()
    assert made[1].destroyed == 1 and made[1].title == "Avatar display" and displays.open_ids() == []


@pytest.mark.parametrize("key, size", [("../x", 256), ("", 256), ("A B", 256), (5, 256), ("d1", "big"), ("d1", True)])
def test_odd_requests_are_refused(key, size):
    with pytest.raises(ValueError):
        DisplayWindows(Window, "http://x").open(key, "n", size)
