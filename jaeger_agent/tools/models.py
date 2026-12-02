"""Standalone model tools; the same inventory backs the desktop picker."""
from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_os.core.tools.tool_registry import register_tool_from_function
from jaeger_agent.core.workspace import get_layout
from jaeger_agent.core import model_catalog
from jaeger_agent.util.tool_permissions import register_guarded_tool, scoped_permission


def list_models() -> dict:
    """List local GGUFs, catalogued downloads, health and registered folders."""
    result = model_catalog.inventory(get_layout().root)
    return {**result, "count": len(result["models"])}


@scoped_permission(PermissionTier.PRIVILEGED, skill="models", operation="download_model")
def download_model(name: str) -> dict:
    """Download a catalogued model after explicit approval. May take minutes."""
    from jaeger_agent.core.model_download import download
    try:
        return download(name.strip())
    except (ValueError, OSError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)}


@requires_tier(PermissionTier.WRITE_LOCAL, skill="models", operation="model_location",
               summary="change the instance's model search folders")
def model_location(action: str, path: str = "") -> dict:
    """Add/remove/list model search folders; persists without a runtime restart."""
    try:
        return model_catalog.change_location(get_layout().root, action, path)
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": str(exc)}


@register_tool_from_function(name="list_models", side_effect="read")
def _t_list_models() -> dict:
    """List local models, cache health, download names and extra model folders."""
    return list_models()


@register_guarded_tool(name="download_model", guarded=download_model, side_effect="write")
def _t_download_model(name: str) -> dict:
    """Download a model listed under registered in list_models. Requires one-action approval."""
    return download_model(name)


@register_guarded_tool(name="model_location", guarded=model_location, side_effect="write")
def _t_model_location(action: str, path: str = "") -> dict:
    """Add/remove/list extra local GGUF folders, shared with the model picker."""
    return model_location(action, path)
