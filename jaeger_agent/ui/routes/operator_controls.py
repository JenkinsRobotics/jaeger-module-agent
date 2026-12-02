"""Settings, scheduling and diagnostics, protected by the host's same-origin gate."""
def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None:
        return None
    from .. import preferences, schedules, settings, updates
    if method == "GET":
        if path == "/api/settings/schema":
            return 200, settings.Settings.model_json_schema()
        if path == "/api/settings/storage":
            return 200, preferences.storage(app)
        if path == "/api/settings/credentials":
            return 200, preferences.credentials(app)
        if path == "/api/settings/export":
            return 200, preferences.export_data(app)
        if path == "/api/updates":
            return 200, updates.manager(app).info()
        if path == "/api/schedules":
            return 200, {"enabled": app.settings.automation.enabled, "schedules": schedules.listing(),
                         "waiting_for": "Voice mode microphone" if app.microphone is not None else app.status}
    if method == "POST":
        if path == "/api/settings/patch":
            return 200, preferences.patch(app, body)
        if path == "/api/settings/credentials/delete":
            return 200, preferences.delete_credential(app, body.get("name"))
        if path == "/api/updates/legacy/preview":
            from ..legacy_upgrade import preview
            return 200, preview(body.get("source"), app.settings.avatar.library_dir)
        if path == "/api/updates/legacy/prepare":
            from ..legacy_upgrade import prepare
            return 200, prepare(body, app.settings.avatar.library_dir)
        if path == "/api/updates/check":
            return 200, updates.manager(app).check()
        if path == "/api/updates/install":
            return 202, updates.manager(app).install(body.get("tag"), body.get("extras"), reinstall=body.get("reinstall") is True)
        if path == "/api/updates/preferences":
            return 200, updates.manager(app).preferences(body.get("automatic"))
        if path == "/api/diagnostics":
            from ...core.selfcheck import run
            return 200, run().to_dict()
        if path == "/api/schedules/save":
            return 200, schedules.save(body)
        if path == "/api/schedules/state":
            return 200, schedules.change(body)
        if path == "/api/scenes/check":
            from ...core.scene import beats
            script = body.get("script")
            if not isinstance(script, str) or not 1 <= len(script) <= 16000:
                raise ValueError("Use 1–16000 characters for a scene")
            return 200, {"beats": beats(script)}
        if path == "/api/scenes/cue":
            if not getattr(app.engine, "scene_status", {}).get("waiting"):
                raise ValueError("There is no scene waiting for a cue")
            return 200, app.submit(body.get("text") or "Continue", kind="cue")
    return None
