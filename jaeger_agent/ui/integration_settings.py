"""Connection catalog and scoped configuration, without reloading the model."""

from ..core.integrations import Integration, Integrations
from . import settings
from .operator_state import BusyError


PRESETS = [
    {
        "id": "aether",
        "title": "Aether Studio & Aether-CAD",
        "description": "CAD and studio tools from your running Aether MCP server.",
        "transport": "streamable_http",
        "url": "http://127.0.0.1:8780/mcp",
    },
    {
        "id": "discord",
        "title": "Discord",
        "description": "Send messages through a bot to channels you allow. Connection checks only verify identity; incoming chat is not connected.",
        "transport": "discord",
        "token_env": "DISCORD_BOT_TOKEN",
    },
    {
        "id": "slack",
        "title": "Slack",
        "description": "Send messages with a bot token and chat:write scope. Allow channel IDs below; incoming chat is not connected.",
        "transport": "slack",
        "token_env": "SLACK_BOT_TOKEN",
    },
    {
        "id": "rea",
        "title": "REA",
        "description": "Reverse Engineer Anything MCP. Testing starts the local command; npx may download its package.",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "rea-agents", "mcp"],
    },
    {
        "id": "minecraft",
        "title": "Minecraft / Mindcraft",
        "description": "Connect your Minecraft MCP bridge. Requires a separately installed bridge; the JaegerAI Mineflayer host is not bundled.",
        "transport": "streamable_http",
        "url": "",
    },
    {
        "id": "blender",
        "title": "Blender",
        "description": "Connect an installed Blender MCP bridge using its HTTP endpoint or local command.",
        "transport": "streamable_http",
        "url": "",
    },
    {
        "id": "resolve",
        "title": "DaVinci Resolve",
        "description": "Connect an installed Resolve MCP bridge. Its own installation and permissions are required.",
        "transport": "streamable_http",
        "url": "",
    },
    {
        "id": "custom",
        "title": "Custom MCP",
        "description": "Connect a Streamable HTTP server or start a local stdio MCP executable.",
        "transport": "streamable_http",
        "url": "",
    },
]


def save(app, values):
    connections = [Integration.model_validate(c) for c in values.get("connections", [])]
    if len({c.name for c in connections}) != len(connections):
        raise ValueError("Integration names must be unique")
    with app.lock:
        app._idle()
        current = [c.model_dump() for c in app.settings.integrations]
        if values.get("expected") != current:
            raise BusyError("Connections changed in another window. Reload before saving.")
        data = app.settings.model_dump()
        data["integrations"] = [c.model_dump() for c in connections]
        candidate = settings.Settings.model_validate(data)
        manager = Integrations(connections)
        for c in connections:
            if c == app.integrations.configs.get(c.name) and c.name in app.integrations.health:
                manager.health[c.name] = app.integrations.health[c.name]
        settings.save(app.settings_path, candidate)
        app.settings, app.integrations = candidate, manager
        app._credentials()
        if app.runtime:
            app.runtime.extra_tools = manager.tools()
            # Refresh existing sessions even when the last connection is removed.
            for session, agent in app.runtime._sessions.items():
                app.runtime._configure_tools(session, agent)
        app.emit("settings")
        return {"settings": candidate.model_dump()}


def test(app, values):
    with app.lock:
        app._credentials()
        manager = app.integrations
    return manager.request(values.get("name"))
