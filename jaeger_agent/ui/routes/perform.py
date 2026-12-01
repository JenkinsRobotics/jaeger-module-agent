"""POST /perform {script}: a scene for the avatar to perform (the agent's scene steps: say, wait, emotion, action, look...)."""


def answer(app, method, path, body):
    if path == "/perform" and method == "POST":
        script = body.get("script")
        if not isinstance(script, str) or not script.strip() or len(script) > 20000:
            return 400, {"error": "A scene is its steps as text"}
        if app.device is None or not app.worker.ready:
            return 503, {"error": "The agent is not ready to perform yet"}
        result = app.device.scene(script)
        return 200, result or {}
    return None
