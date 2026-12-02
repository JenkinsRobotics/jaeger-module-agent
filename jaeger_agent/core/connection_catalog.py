"""Read the same connection configuration used by the standalone operator."""
import json
from .connection_presets import PRESETS
from .host_services import service
from .integrations import Integration, Integrations
from .workspace import get_layout


def manager():
    provider = service("integrations")
    if provider:
        return provider()
    path = get_layout().root / "operator.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    return Integrations([Integration.model_validate(c) for c in data.get("integrations", [])])


def listing():
    connections = manager()
    rows = [{"name": c.name, "kind": c.transport, "configured": True,
             "enabled": c.enabled, "allowed_tools": list(c.allowed_tools),
             "status": ("disabled" if not c.enabled else
                        "connected" if connections.health.get(c.name, {}).get("connected") else "not_verified")}
            for c in connections.configs.values()]
    known = {c.name for c in connections.configs.values()}
    rows += [{"name": p["id"], "description": p["description"], "kind": p["transport"],
              "configured": False, "enabled": False, "status": "not_configured"}
             for p in PRESETS if p["id"] not in known]
    return rows


def setup(name):
    preset = next((p for p in PRESETS if p["id"] == name), None)
    if preset is None:
        return None
    return {"plugin": name, "manifest_description": preset["description"], "preset": preset,
            "steps": ["Open Settings → Plugins & integrations.",
                      "Add the connection and supply its endpoint or command and required credential.",
                      "Save, test and discover its tools, then grant only the tools and channels you want.",
                      "Enable and save the connection. Individual external actions still require approval."]}
