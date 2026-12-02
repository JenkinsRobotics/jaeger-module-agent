"""Display windows: the avatar in native windows of its own, one per virtual display (the Outputs page).

A display window shows the page's display surface (/?surface=display), which follows the avatar the agent wears.
It stays open when the main window is closed, so it can sit on another monitor while the robot is spoken to.
"""

import re
import threading
from urllib.parse import urlencode

IDS = re.compile(r"[a-z0-9]{1,24}")


class DisplayWindows:
    def __init__(self, create, base):
        """create: webview.create_window. base: the app's own address."""
        self.create, self.base = create, base
        self.windows, self.lock = {}, threading.Lock()

    def open(self, key, name, size):
        if not isinstance(key, str) or not IDS.fullmatch(key):
            raise ValueError("A display is named by letters and digits")
        if not isinstance(size, (int, float)) or isinstance(size, bool):
            raise ValueError("A display's size is a number")
        size = max(160, min(int(size), 1024))
        title = (name if isinstance(name, str) else "").strip()[:40] or "Avatar display"
        with self.lock:
            window = self.windows.get(key)
        if window:
            window.show()
            return True
        window = self.create(title, f"{self.base}/?{urlencode({'surface': 'display', 'id': key})}",
                             width=size, height=size + 28, min_size=(160, 160), background_color="#000000")
        with self.lock:
            self.windows[key] = window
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
            window.destroy()
        return bool(window)

    def open_ids(self):
        with self.lock:
            return sorted(self.windows)

    def close_all(self):
        for key in self.open_ids():
            self.close(key)
