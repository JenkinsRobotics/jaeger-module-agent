"""Connection setup metadata shared by tools and the desktop."""

PRESETS = [
    {"id": "homeassistant", "title": "Home Assistant", "description": "Inspect allowed entities and call explicitly granted services on your Home Assistant server.", "transport": "homeassistant", "url": "http://homeassistant.local:8123", "token_env": "HOME_ASSISTANT_TOKEN"},
    {"id": "fal", "title": "fal.ai media generation", "description": "Generate images, video or audio with allowed fal model endpoints. Submission is paid; testing only checks model pricing.", "transport": "fal", "token_env": "FAL_KEY", "allowed_targets": ["fal-ai/flux/schnell"]},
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
