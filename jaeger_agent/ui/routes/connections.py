"""Operator-owned connections; all mutations pass the host origin check."""


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None:
        return None
    from .. import integration_settings as config

    if method == "GET" and path == "/api/integrations/presets":
        return 200, config.PRESETS
    if method == "POST" and path == "/api/integrations/save":
        return 200, config.save(app, body)
    if method == "POST" and path == "/api/integrations/test":
        return 200, config.test(app, body)
    return None
