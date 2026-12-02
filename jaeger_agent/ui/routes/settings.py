"""Validated project settings with live body swaps and panel calibration."""


def answer(app, method, path, body):
    if path != "/settings":
        return None
    if method == "POST":
        try:
            return 200, app.apply_settings({k: v for k, v in body.items() if k != "?"})
        except (ValueError, RuntimeError, OSError) as exc:
            return 400, {"error": str(exc)}
    operator = getattr(app, "operator", None)
    enabled = operator.settings.avatar.enabled if operator else bool(app.avatar)
    active = app.settings.get("player", {}).get("avatar", "") if enabled else ""
    return 200, {"settings": app.settings, "restart": [], "active_avatar": active}
