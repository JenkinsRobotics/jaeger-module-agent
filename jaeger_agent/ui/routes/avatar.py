"""The avatar the app wears.

    GET  /avatar                     who is on stage: {name, look, offers, status, state, stream}
    POST /avatar/control {op, value} a command to the avatar (the same avatar-control/v1 the agent uses)

See routes/__init__.py for the contract.
"""

STATE = ("emotion", "reaction", "act", "speaking", "jaw", "wide", "round", "teeth", "gaze")


def answer(app, method, path, body):
    if path == "/avatar" and method == "GET":
        avatar = app.avatar
        if avatar is None:
            return 200, {
                "name": app.config["name"],
                "look": "",
                "offers": {"emotions": [], "reactions": [], "actions": []},
                "status": "",
                "state": {},
                "stream": None,
            }
        snapshot = avatar.controller.snapshot()
        channel = getattr(avatar, "channel", None)
        return (
            200,
            {
                "name": avatar.name,
                "look": app.config.get("look", ""),
                "offers": avatar.manifest["capabilities"] and avatar.offers,
                "status": getattr(avatar, "status", ""),
                "state": {k: snapshot.get(k, 0) for k in STATE},
                "renderer": getattr(
                    avatar, "renderer", ""
                ),  # what draws her: webgpu, webgl or canvas ('' for the bundle, or before her page has loaded)
                "stream": {"width": channel.width, "height": channel.height, "fps": channel.fps}
                if channel
                else None,
            },
        )
    if path == "/avatar/control" and method == "POST":
        if app.avatar is None:
            return 404, {"error": "No avatar is on stage"}
        return 200, app.avatar.control(body.get("op"), body.get("value"), 8000)
    return None
