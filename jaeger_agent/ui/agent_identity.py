"""Agent-callable name changes share the operator's validated settings store."""
from . import settings


def set_name(app, name):
    with app.lock:
        old = app.settings.robot_name
        candidate = app.settings.model_copy(update={"robot_name": name})
        settings.save(app.settings_path, candidate)
        app.settings = candidate
    app.emit("settings")
    return {"ok": True, "old_name": old, "name": name,
            "note": "Agent name saved; the current conversation and runtime are retained."}
