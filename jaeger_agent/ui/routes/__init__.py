"""The screen server's routes, one module per subject. Adding a module here adds its routes: nothing else is edited.

Each module has

    answer(app, method, path, body) -> (status, data) | None

`app` is the Screen (app.worker, app.players, app.avatar, app.settings, app.hardware, app.device, app.config).
`method` is "GET" or "POST"; `body` is the request's JSON object ({} for a GET); `query` values arrive in
body["?"] as a dict of strings. `data` is JSON, or a reply from replies.py: Stream(chunks) for bytes that keep
coming, File(path) for a file from disk, Bytes(data, kind) for bytes in hand. None means "not my path". An
error is (4xx, {"error": "<a sentence the page can show as it is>"}).

Modules are asked in name order; the first answer wins. Keep each module to one subject.

An app built on the agent adds its own with `register(routes)` (or `--routes its.module` on the command line):
anything with that same `answer`. App routes are asked before the built-in ones, so an app may answer a path of
the agent's in its own way, except the RESERVED paths: who may do what is the owner's to say, in the agent's own
pages. Every route, built in or not, is behind the same request guard (guard.py, and X-Jaeger-Request on a POST).

A module that takes large requests says so, per path: `LIMITS = {"/api/speak": 16_000_000}` (bytes). Other
paths keep the host's limit.
"""

import importlib
import pkgutil

BUILT_IN = [
    importlib.import_module(f"{__name__}.{found.name}")
    for found in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name)
]
MODULES = list(BUILT_IN)                  # what is asked, in order
RESERVED = ("/api/permissions",)          # only the built-in routes answer these
LARGEST = 64_000_000                      # no route may ask for more


def register(routes, *, first=True):
    """Add an app's routes: a module or object with `answer(app, method, path, body)`, and `LIMITS` if it needs one."""
    if not callable(getattr(routes, "answer", None)):
        raise TypeError("Routes need answer(app, method, path, body)")
    if routes not in MODULES:
        MODULES.insert(0, routes) if first else MODULES.append(routes)
    return routes


def limit(path, default):
    """The largest request body `path` takes, in bytes."""
    asked = [getattr(module, "LIMITS", {}).get(path, 0) for module in MODULES]
    return min(LARGEST, max(default, *asked))


def answer(app, method, path, body):
    for module in BUILT_IN if path.startswith(RESERVED) else MODULES:
        found = module.answer(app, method, path, body)
        if found is not None:
            return found
    return None
