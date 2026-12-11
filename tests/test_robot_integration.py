"""A robot's capability server: each granted capability becomes the agent's own tool."""

from jaeger_agent.core.integrations import Integration, Integrations

TOOLS = [
    {"name": "status", "description": "Mode and offers.", "read_only": True,
     "schema": {"type": "object", "properties": {}, "required": []}},
    {"name": "look_at", "description": "Turn the head.",
     "schema": {"type": "object", "properties": {"direction": {"type": "string", "enum": ["center", "left"], "default": "center"}}, "required": []}},
    {"name": "emote", "description": "Show a feeling.",
     "schema": {"type": "object", "properties": {"emotion": {"type": "string"}}, "required": ["emotion"]}},
]


def test_granted_capabilities_become_tools_named_for_the_robot(monkeypatch):
    calls = []
    def request(self, name, tool=None, arguments=None):
        if tool is None:
            return {"ok": True, "tools": TOOLS}
        calls.append((name, tool, arguments))
        return {"ok": True, "output": "{}"}
    monkeypatch.setattr(Integrations, "request", request)
    robot = Integration(name="mochi", transport="stdio", command="python", preset="robot", enabled=True,
                        allowed_tools=["status", "look_at"])     # emote not granted
    other = Integration(name="files", transport="stdio", command="python", enabled=True, allowed_tools=["read"])
    tools = {t.name: t for t in Integrations([robot, other]).tools()}
    assert "mochi_status" in tools and "mochi_look_at" in tools and "mochi_emote" not in tools
    assert not any(name.startswith("files_") for name in tools)          # only robots get tools of their own
    assert tools["mochi_status"].side_effect == "read" and tools["mochi_look_at"].side_effect == "hardware"
    schema = tools["mochi_look_at"].args_model.model_json_schema()
    assert schema["properties"]["direction"]["enum"] == ["center", "left"]
    tools["mochi_look_at"].fn(direction="left")
    assert calls == [("mochi", "look_at", {"direction": "left"})]
