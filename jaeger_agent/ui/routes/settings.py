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
    selected = operator.settings.avatar if operator else None
    default = getattr(operator.settings, "avatar_default", None) if operator else None
    return 200, {"settings": app.settings, "restart": [], "active_avatar": active,
                 "selected_avatar": f"{selected.pack}/{selected.representation}" if selected and getattr(selected, "apply_persona", False) else active,
                 "selected_profile": getattr(selected, "profile", "") if selected else "",
                 "default_profile": getattr(default, "profile", "") if default else "",
                 "default_avatar": f"{default.pack}/{default.representation}" if default else active}
