"""Display windows: opened once per display, forgotten when closed, and startup displays come back where they were."""

import json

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
        self.events = type("Events", (), {"closed": Event(), "closing": Event()})()
        self.shown = self.destroyed = 0
        self.x, self.y = options.get("x", 10), options.get("y", 20)
        self.width, self.height = options["width"], options["height"]

    def show(self):
        self.shown += 1

    def destroy(self):
        self.destroyed += 1


def maker(made):
    return lambda *a, **k: made.append(Window(*a, **k)) or made[-1]


def test_open_once_then_close():
    made = []
    displays = DisplayWindows(maker(made), "http://127.0.0.1:1")
    assert displays.open("d1", "  Desk  ", 5000) and displays.open("d1", "Desk", 512)
    assert len(made) == 1 and made[0].shown == 1 and made[0].title == "Desk"
    assert made[0].url == "http://127.0.0.1:1/?surface=display&id=d1"
    assert made[0].options["width"] == 1024 and "js_api" in made[0].options
    assert displays.open_ids() == ["d1"]
    made[0].events.closed.calls[0]()  # the person closed the window
    assert displays.open_ids() == [] and not displays.close("d1")
    displays.open("d2", None, 256)
    displays.close_all()
    assert made[1].destroyed == 1 and made[1].title == "Avatar display" and displays.open_ids() == []


def test_a_startup_display_reopens_where_it_was_and_a_popup_does_not(tmp_path):
    saved, made = tmp_path / "state/displays.json", []
    displays = DisplayWindows(maker(made), "http://x", saved)
    displays.open("desk", "Desk", 512)
    displays.open("popup", "Avatar window", 512)
    assert displays.set_startup("desk", True, "Desk", 512) == ["desk"]
    made[0].x, made[0].y, made[0].width, made[0].height = 2600, -300, 800, 700   # dragged to another monitor
    displays.close_all()   # the app quits

    again = []
    restarted = DisplayWindows(maker(again), "http://x", saved)
    restarted.restore()
    assert [w.title for w in again] == ["Desk"]
    assert {k: again[0].options[k] for k in ("x", "y", "width", "height")} == {"x": 2600, "y": -300, "width": 800, "height": 700}
    assert restarted.set_startup("desk", False) == [] and json.loads(saved.read_text()) == {}


def test_a_damaged_startup_file_is_ignored(tmp_path):
    saved = tmp_path / "displays.json"
    saved.write_text('{"../x": {"name": "n", "size": 5}, "ok": {"name": "Ok", "size": 300, "x": "left"}, "bad": 7}')
    assert DisplayWindows(Window, "http://x", saved).startup == {"ok": {"name": "Ok", "size": 300}}
    saved.write_text("not json")
    assert DisplayWindows(Window, "http://x", saved).startup == {}
    saved.write_text('{"bad": {"size": Infinity}, "ok": {"size": 512, "x": NaN, "y": 0, "width": 500, "height": 500}}')
    assert DisplayWindows(Window, "http://x", saved).startup == {"ok": {"name": "Avatar display", "size": 512}}


@pytest.mark.parametrize("key, size", [("../x", 256), ("", 256), ("A B", 256), (5, 256), ("d1", "big"), ("d1", True), ("d1", float("inf")), ("d1", float("nan"))])
def test_odd_requests_are_refused(key, size):
    displays = DisplayWindows(Window, "http://x")
    with pytest.raises(ValueError):
        displays.open(key, "n", size)
    with pytest.raises(ValueError):
        displays.set_startup(key, True, "n", size)
