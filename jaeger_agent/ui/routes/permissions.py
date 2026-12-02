"""Review the desktop policy and answer a pending request exactly once."""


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
        return 200, app.approvals.decide(body.get("id"), body.get("approved"))
    return None
