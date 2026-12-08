"""Startup splash: the app's windows stay hidden until the agent is loaded, warmed and primed.

The service reports ``ready`` only after the model is loaded and the first turn's exact
prefix is prefilled (``runtime.warmup`` / the voice engine's ``load``), so ``/health``
saying ``ready`` is the whole gate. Look ported from JaegerAI's Swift SplashWindow.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
import time

HERE = Path(__file__).parent
UP = {"ready", "working"}          # working: attached to a service that is already busy
SETTLED = UP | {"error", "stopped"}  # stopped: nothing is coming; show the app so the user can start it


def page(title, icon_url):
    hero = "data:image/jpeg;base64," + base64.b64encode((HERE / "splash_hero.jpg").read_bytes()).decode()
    from html import escape
    return ((HERE / "splash.html").read_text().replace("__HERO__", hero)
            .replace("__ICON__", escape(icon_url, quote=True)).replace("__TITLE__", escape(title)))


def state(health):
    """The splash's view of one ``/health`` reply (``None`` while the service is not answering)."""
    if health is None:
        return {"stages": {"service": ["running", "Starting the agent service"]},
                "headline": "Booting", "detail": "Starting the agent service"}
    status, model = health.get("status"), health.get("model") or "the configured model"
    stages = {"service": ["done", "Online"]}
    if status == "starting":
        stages |= {"model": ["running", f"Loading {model}"], "prime": ["running", "Prefilling tools and instructions"]}
        return {"stages": stages, "headline": "Waking the agent", "detail": f"Loading and warming {model}"}
    if status in UP:
        stages |= {"model": ["done", model], "prime": ["done", "First reply will be fast"]}
        return {"stages": stages, "headline": "Ready", "detail": f"{model} is loaded and primed", "progress": 1}
    if status == "error":
        stages |= {"model": ["failed", health.get("error") or "Failed to start"]}
        return {"stages": stages, "headline": "Continuing without a model", "detail": health.get("error") or "", "progress": 1}
    stages |= {"model": ["pending", "Not started"]}
    return {"stages": stages, "headline": "Agent is stopped", "detail": "Start it from the app", "progress": 1}


def watch(client, splash, show, *, unreachable_s=30, poll_s=0.4):
    """Mirror ``/health`` onto the splash until it settles, then ``show()`` the app and close the splash.

    Always ends in ``show()``: a splash that never lets go is worse than an early window."""
    try:
        splash.events.loaded.wait(15)
        last_seen = time.monotonic()
        while True:
            try:
                health = client.request("/health")
                last_seen = time.monotonic()
            except (OSError, ValueError):
                health = None
            view = state(health)
            splash.evaluate_js(f"update({json.dumps(view)})")
            status = (health or {}).get("status")
            if status in SETTLED or time.monotonic() - last_seen > unreachable_s:
                break
            time.sleep(poll_s)
        if status in UP:
            splash.evaluate_js(f"finish({json.dumps(view['detail'])})")
        time.sleep(1.8 if status in UP else 3)   # hold SYSTEM ONLINE (or the error) long enough to read
    except Exception:   # the splash is cosmetic; never strand the app behind it
        import logging
        logging.getLogger("jaeger_agent.desktop").exception("Startup splash failed")
    finally:
        show()
        try:
            splash.destroy()
        except Exception:
            pass


if __name__ == "__main__":   # python -m jaeger_agent.ui.splash — self-check, no GUI
    assert state(None)["stages"]["service"][0] == "running"
    assert state({"status": "starting", "model": "m"})["stages"]["model"] == ["running", "Loading m"]
    assert state({"status": "ready", "model": "m"})["progress"] == 1
    assert state({"status": "error", "error": "boom"})["stages"]["model"] == ["failed", "boom"]

    class Health:   # starting, starting, ready
        replies = [{"status": "starting"}, {"status": "starting"}, {"status": "ready"}]
        def request(self, _): return self.replies.pop(0)
    class Splash:
        js = []
        class events:
            class loaded:
                wait = staticmethod(lambda _t: True)
        def evaluate_js(self, code): self.js.append(code)
        def destroy(self): self.js.append("destroyed")
    shown, splash = [], Splash()
    time.sleep = lambda _s: None
    watch(Health(), splash, lambda: shown.append(1), poll_s=0)
    assert shown == [1] and splash.js[-2].startswith("finish(") and splash.js[-1] == "destroyed", splash.js

    class Down:   # never answers: the app still shows
        def request(self, _): raise OSError
    ticks = iter(range(0, 1000, 10))
    time.monotonic = lambda: next(ticks)
    shown.clear()
    watch(Down(), Splash(), lambda: shown.append(1), poll_s=0)
    assert shown == [1]
    print("ok")
