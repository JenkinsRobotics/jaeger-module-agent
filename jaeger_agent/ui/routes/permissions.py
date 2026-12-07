"""Review the desktop policy, answer a pending request exactly once, and list or revoke standing rules."""


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None:
        return None
    if method == "GET" and path == "/api/permissions":
        from jaeger_os.core.safety.permissions import current_policy

        return 200, {
            "host_mode": current_policy().mode.name,
            "tools_enabled": app.settings.agent.tools_enabled,
            "read_only": app.settings.agent.read_only_tools,
            "pending": app.approvals.listing(),
        }
    if method == "POST" and path == "/api/permissions/answer":
        return 200, app.approvals.decide(body.get("id"), body.get("approved"), body.get("always", False))
    rules = app.approvals.rules
    if method == "GET" and path == "/api/permissions/rules":
        return 200, {"rules": rules.listing() if rules else []}
    if method == "POST" and path == "/api/permissions/rules/revoke":
        if not (rules and rules.revoke(body.get("id"))):
            return 404, {"error": "That rule was already revoked."}
        return 200, {"ok": True}
    return None
