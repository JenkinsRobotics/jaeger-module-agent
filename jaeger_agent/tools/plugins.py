"""Integration inventory and setup guides; never activates plugins or grants tools."""
from jaeger_os.core.tools.tool_registry import register_tool_from_function
from jaeger_agent.core import connection_catalog
from jaeger_agent.core.host_services import service
from jaeger_agent.core.plugin_inventory import manifests, requirements, module_rows


def list_plugins() -> dict:
    """List configured connections, setup presets and instance plugin manifests."""
    rows = connection_catalog.listing()
    for manifest in manifests():
        rows.append({"name": manifest["name"], "description": manifest.get("description", ""),
                     "kind": "manifest", "version": manifest.get("version"), **requirements(manifest),
                     "enabled": False})
    rows.extend(module_rows())
    extra = service("plugin_catalog")
    if extra:
        rows.extend(extra())
    return {"plugins": rows, "count": len(rows)}


def setup_plugin(name: str) -> dict:
    """Return configuration steps, without installing code or sending messages."""
    name = (name or "").strip().lower()
    preset = connection_catalog.setup(name)
    if preset:
        return preset
    manifest = next((m for m in manifests() if m["name"].lower() == name), None)
    if manifest:
        checks = requirements(manifest)
        return {"plugin": name, **checks, "blocked": not checks["platform_ok"],
                "steps": ["Install missing dependencies using this plugin's own installation instructions.",
                          "Configure required credentials in Settings → Credentials.",
                          "Connect its supported MCP endpoint or module through Plugins & integrations."]}
    module = next((m for m in module_rows() if m["name"] == name), None)
    if module:
        return {**module, "plugin": name, "blocked": not module["platform_ok"],
                "steps": [module["note"], "Use the installed module's setup guide for dependencies and credentials."]}
    return {"plugin": name, "error": "Unknown plugin; use list_plugins for the catalog"}


@register_tool_from_function(name="list_plugins", side_effect="read")
def _t_list_plugins() -> dict:
    """List integrations and plugins with configuration, enabled state and requirements."""
    return list_plugins()


@register_tool_from_function(name="setup_plugin", side_effect="read")
def _t_setup_plugin(name: str) -> dict:
    """Explain how to configure a plugin or integration. Does not install or activate it."""
    return setup_plugin(name)
