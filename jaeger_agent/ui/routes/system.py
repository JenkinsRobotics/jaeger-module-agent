"""What is running, and starting the app again.

GET  /system                 {ready, parts: {agent, voice, hearing: {module, version, compute, model, ...}}, tools, avatar, why}
POST /app/restart            the app closes and opens again with its saved settings (a newly chosen avatar is worn)
"""


def answer(app, method, path, body):
    if path == "/system" and method == "GET":
        report = app.worker.report or {}
        parts = {
            name: report[name]
            for name in ("agent", "voice", "hearing")
            if isinstance(report.get(name), dict)
        }
        return 200, {
            "ready": bool(app.worker.ready),
            "why": app.worker.why,
            "parts": parts,
            "tools": (report.get("agent") or {}).get("tools"),
            "context": report.get("ctx"),
            "avatar": app.config.get("look", ""),
            "renderer": getattr(app.avatar, "renderer", ""),
            "can_restart": app.restart is not None,
            "runtime": "operator" if getattr(app, "operator", None) else "body",
        }
    if path == "/app/restart" and method == "POST":
        if app.restart is None:
            return 404, {"error": "This app was not started in a way it can restart itself"}
        app.restart()
        return 200, {}
    return None
