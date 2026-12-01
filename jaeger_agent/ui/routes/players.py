"""The screen server's routes for looks and virtual players (players.py), kept out of serve.py.

    GET  /looks                      every look of every shipped pack, as the engine describes it
    GET  /players                    the open players
    POST /players {look, size, fps}  open one
    POST /players/<id>/control {op, value}   /popout   /close

See routes/__init__.py for the contract.
"""

from ..players import PlayerError


def answer(app, method, path, body):
    players = app.players
    if path == "/looks" and method == "GET":
        return 200, app.face.pack_looks()
    if not (path == "/players" or path.startswith("/players/")):
        return None
    if players is None:
        return 404, {"error": "This app has no virtual players"}
    try:
        parts = path.strip("/").split("/")
        if len(parts) == 1:
            if method == "GET":
                return 200, players.list()
            return 200, players.open(
                body.get("look"),
                body.get("size", 256),
                body.get("fps", 30),
                body.get("params"),
                body.get("adapter"),
            )
        if method == "POST" and len(parts) == 3:
            key, action = parts[1], parts[2]
            if action == "control":
                return 200, players.control(key, body.get("op"), body.get("value"))
            if action == "popout":
                return 200, {"native": players.popout(key)}
            if action == "close":
                players.close(key)
                return 200, {}
        return 404, {"error": "No such route"}
    except PlayerError as exc:
        return exc.code, {"error": str(exc)}
