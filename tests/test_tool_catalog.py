"""Inventory grouping must neither hide tools nor change their admission metadata."""
from types import SimpleNamespace

from pydantic import BaseModel

from jaeger_agent import ToolDef
from jaeger_agent.ui.operator_catalog import tools
from jaeger_agent.ui.tool_catalog import display_category


class Empty(BaseModel):
    pass


def entry(name, side_effect="", toolset=""):
    return ToolDef(name, f"Describe {name}", Empty, lambda: None,
                   side_effect=side_effect, toolset=toolset)


def test_catalog_uses_existing_bundles_and_keeps_future_tools():
    for name, expected in {
        "read_file": "Files & code", "remember": "Memory & identity",
        "schedule_prompt": "Tasks & scheduling", "delegate_status": "Tasks & scheduling",
        "benchmark_skill": "Skills & learning", "browser": "Web & media",
        "computer_click": "Computer & applications", "set_avatar_state": "Robot & avatar",
        "integration_call": "Integrations & messaging", "list_models": "Models & system",
        "new_vendor_tool": "Other tools",
    }.items():
        assert display_category(name) == expected
    assert display_category("new_file_tool", "files") == "Files & code"


def test_catalog_preserves_access_and_uses_runtime_helper_override(monkeypatch):
    from jaeger_os.core.tools import tool_registry

    registry = [entry("read_file", "read"), entry("write_file"), entry("new_vendor_tool"),
                entry("delegate_task")]
    helper = entry("delegate_task", "external")
    helper.description = "Bounded helper"
    monkeypatch.setattr(tool_registry, "get_tools", lambda: registry)
    settings = SimpleNamespace(disabled_tools=[], tools_enabled=True, read_only_tools=True)
    app = SimpleNamespace(
        settings=SimpleNamespace(agent=settings), session="chat",
        integrations=SimpleNamespace(tools=lambda: [entry("integration_call", "external")]),
        runtime=SimpleNamespace(_sessions={"chat": object()}, helpers=SimpleNamespace(tools=lambda *_: [helper])),
    )
    result = tools(app)
    rows = {t["name"]: t for t in result}
    assert len(rows) == len(result) == 5  # the runtime helper replaces its legacy twin
    assert result[0]["display_category"] == "Files & code"
    assert rows["delegate_task"]["description"] == "Bounded helper"
    assert rows["delegate_task"]["side_effect"] == "external"
    assert rows["write_file"]["side_effect"] == "unclassified"
    assert rows["new_vendor_tool"]["display_category"] == "Other tools"
    assert rows["read_file"]["enabled"]
    assert all(not t["enabled"] for t in result if t["side_effect"] != "read")
    settings.read_only_tools = False
    settings.disabled_tools = ["read_file"]
    assert not next(t for t in tools(app) if t["name"] == "read_file")["enabled"]
    settings.tools_enabled = False
    assert all(not t["enabled"] for t in tools(app))
