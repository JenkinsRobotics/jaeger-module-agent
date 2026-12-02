"""Explicit operator actions; agent-originated downloads use permission checks."""
def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or not path.startswith("/api/models/"):
        return None
    if path == "/api/models/catalog" and method == "GET":
        return 200, app.model_manager.snapshot(app.settings.agent.model_path)
    if method == "POST":
        if path == "/api/models/location":
            from ...core.model_catalog import change_location
            return 200, change_location(app.root, body.get("action", "list"), body.get("path", ""))
        if path == "/api/models/download":
            return 200, app.model_manager.start(body.get("name"))
        if path == "/api/models/download/cancel":
            app.model_manager.cancel.set()
            return 200, {"ok": True}
    return None
