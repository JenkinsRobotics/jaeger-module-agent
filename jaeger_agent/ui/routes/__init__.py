"""The screen server's routes, one module per subject. Adding a module here adds its routes: nothing else is edited.

Each module has

    answer(app, method, path, body) -> (status, data) | None

`app` is the Screen (app.worker, app.players, app.avatar, app.settings, app.hardware, app.device, app.config).
`method` is "GET" or "POST"; `body` is the request's JSON object ({} for a GET); `query` values arrive in
body["?"] as a dict of strings. `data` is JSON, or a reply from replies.py: Stream(chunks) for bytes that keep
coming, File(path) for a file from disk, Bytes(data, kind) for bytes in hand. None means "not my path". An
error is (4xx, {"error": "<a sentence the page can show as it is>"}).

Modules are asked in name order; the first answer wins. Keep each module to one subject.
"""

import importlib
import pkgutil

MODULES = [
    importlib.import_module(f"{__name__}.{found.name}")
    for found in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name)
]


def answer(app, method, path, body):
    for module in MODULES:
        found = module.answer(app, method, path, body)
        if found is not None:
            return found
    return None
