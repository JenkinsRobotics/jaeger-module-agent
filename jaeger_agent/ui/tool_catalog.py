"""Display groups derived from the agent's existing toolsets, not admission policy."""
from ..schemas.tool_bundles import JAEGER_TOOLSETS
from ..skill_registry.toolset_scoping import TOOLSETS

# Bundle membership includes the core tools that are absent from loadable sets.
# First match wins for tools included in more than one bundle.
GROUPS = (
    ("Files & code", ("files", "code"), ()),
    ("Memory & identity", ("memory", "sessions"), ("people",)),
    ("Tasks & scheduling", ("planning", "kanban", "schedule", "delegate"), ()),
    ("Web & media", ("web", "media", "browser"), ("ocr", "media_control")),
    ("Skills & learning", ("skills",), ("bench",)),
    ("Computer & applications", ("computer", "host_ui"),
     ("shortcuts", "spotlight", "calendar", "contacts", "reminders", "notes", "clipboard", "notifications", "system_control")),
    ("Robot & avatar", ("avatar",), ("smart_home",)),
    ("Integrations & messaging", ("comm",), ("email",)),
    ("Models & system", ("host", "time", "math", "toolset_mgmt"), ("models",)),
    ("Other tools", (), ()),
)

# Runtime-provided tools are not part of the static bundle catalogue.
RUNTIME_GROUPS = {
    "delegate_status": "Tasks & scheduling",
    "use_skill": "Skills & learning",
    "list_integrations": "Integrations & messaging",
    "integration_tools": "Integrations & messaging",
    "integration_call": "Integrations & messaging",
    "list_tools": "Models & system",
    "describe_tool": "Models & system",
}


def display_category(name: str, toolset: str = "") -> str:
    """Classify presentation only; unknown and custom tools remain visible."""
    if name in RUNTIME_GROUPS:
        return RUNTIME_GROUPS[name]
    for label, bundles, sets in GROUPS:
        if toolset and toolset in (*bundles, *sets):
            return label
        if any(name in JAEGER_TOOLSETS[b]["tools"] for b in bundles):
            return label
        if any(name in TOOLSETS[s] for s in sets):
            return label
    return "Other tools"


def catalog_order(tool):
    category = display_category(tool.name, tool.toolset)
    return next(i for i, group in enumerate(GROUPS) if group[0] == category), tool.name
