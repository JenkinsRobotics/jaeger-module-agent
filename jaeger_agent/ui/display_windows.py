"""Display windows: the avatar in native windows of its own, one per virtual display (the Outputs page).

A display window shows the page's display surface (/?surface=display), the same avatar view as in the chat.
It stays open when the main window is closed, so it can sit on another monitor while the robot is spoken to.

A display marked to open at startup is kept in a file with the place it was last seen, and restore() opens it
there when the app starts. A display not marked is a pop-up: it is gone when closed.
"""

import json
import math
import re
import threading
from pathlib import Path
from urllib.parse import urlencode

IDS = re.compile(r"[a-z0-9]{1,24}")
MOST = 8  # ponytail: a fixed limit on saved displays; raise it if a robot really has more screens


def checked(key, name, size):
    if not isinstance(key, str) or not IDS.fullmatch(key):
        raise ValueError("A display is named by letters and digits")
    if not isinstance(size, (int, float)) or isinstance(size, bool) or not math.isfinite(size):
        raise ValueError("A display's size is a number")
    title = (name if isinstance(name, str) else "").strip()[:40] or "Avatar display"
    return key, title, max(160, min(int(size), 1024))


class DisplayWindows:
    def __init__(self, create, base, saved=None):
        """create: webview.create_window. base: the app's own address. saved: the file of startup displays.
        Set `api` to what a display's page may call."""
        self.create, self.base, self.api = create, base, None
        self.saved = Path(saved) if saved else None
        self.windows, self.lock = {}, threading.Lock()
        self.startup = self._read()

    def _read(self):
        try:
            rows = json.loads(self.saved.read_text(encoding="utf-8"))
        except (AttributeError, OSError, ValueError):
            return {}
        kept = {}
        for key, row in rows.items() if isinstance(rows, dict) else ():
            try:
                key, name, size = checked(key, row.get("name"), row.get("size"))
            except (ValueError, AttributeError):
                continue
            place = {k: int(row[k]) for k in ("x", "y", "width", "height")
                     if isinstance(row.get(k), (int, float)) and not isinstance(row[k], bool) and math.isfinite(row[k])}
            if place.get("width", 0) < 100 or place.get("height", 0) < 100:
                place = {}
            kept[key] = {"name": name, "size": size, **(place if len(place) == 4 else {})}
        return dict(list(kept.items())[:MOST])

    def _write(self):
        if self.saved:
            self.saved.parent.mkdir(parents=True, exist_ok=True)
            self.saved.write_text(json.dumps(self.startup, indent=1), encoding="utf-8")

    def _remember_place(self, key, window):
        """Where a startup display is now, so it opens there next time."""
        with self.lock:
            row = self.startup.get(key)
            if not row:
                return
            try:
                place = {k: int(getattr(window, k)) for k in ("x", "y", "width", "height")}
            except (TypeError, ValueError, AttributeError):
                return
            if place["width"] < 100 or place["height"] < 100:   # a window being torn down reports nothing useful
                return
            row.update(place)
            self._write()

    def open(self, key, name, size):
        key, title, size = checked(key, name, size)
        with self.lock:
            window = self.windows.get(key)
            row = dict(self.startup.get(key) or {})
        if window:
            window.show()
            return True
        place = {k: row[k] for k in ("x", "y", "width", "height")} if "x" in row else {"width": size, "height": size + 28}
        window = self.create(title, f"{self.base}/?{urlencode({'surface': 'display', 'id': key})}",
                             min_size=(160, 160), background_color="#000000", js_api=self.api, **place)
        with self.lock:
            self.windows[key] = window
        window.events.closing += lambda: self._remember_place(key, window)
        window.events.closed += lambda: self._forget(key, window)
        return True

    def _forget(self, key, window):
        with self.lock:
            if self.windows.get(key) is window:
                del self.windows[key]

    def close(self, key):
        with self.lock:
            window = self.windows.pop(key, None)
        if window:
            self._remember_place(key, window)
            window.destroy()
        return bool(window)

    def open_ids(self):
        with self.lock:
            return sorted(self.windows)

    def set_startup(self, key, on, name=None, size=512):
        """Mark a display to open when the app starts, or not. Its place is remembered from then on."""
        key, title, size = checked(key, name, size)
        with self.lock:
            if on:
                if key not in self.startup and len(self.startup) >= MOST:
                    raise ValueError(f"At most {MOST} displays open at startup")
                self.startup[key] = {**self.startup.get(key, {}), "name": title, "size": size}
            else:
                self.startup.pop(key, None)
            self._write()
            window = self.windows.get(key)
        if on and window:
            self._remember_place(key, window)
        return self.startup_ids()

    def startup_ids(self):
        with self.lock:
            return sorted(self.startup)

    def restore(self):
        """Open every startup display where it was. One that cannot open does not stop the others."""
        with self.lock:
            rows = list(self.startup.items())
        for key, row in rows:
            try:
                self.open(key, row["name"], row["size"])
            except Exception:
                import traceback
                traceback.print_exc()

    def close_all(self):
        for key in self.open_ids():
            self.close(key)
