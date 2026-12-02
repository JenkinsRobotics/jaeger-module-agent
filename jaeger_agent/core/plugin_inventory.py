"""Read-only plugin/module requirements; discovery never activates a channel."""
import importlib.util
import os
import sys

import yaml

from .credentials import CredentialError, get_credential
from .workspace import get_layout


def names(value):
    return [s for s in value if isinstance(s, str) and s.strip()] if isinstance(value, (list, tuple)) else []


def requirements(manifest):
    required = manifest.get("requires")
    required = required if isinstance(required, dict) else {}
    libs, creds = {}, {}
    aliases = {"discord.py": "discord", "python-telegram-bot": "telegram", "webrtcvad-wheels": "webrtcvad"}
    for name in names(required.get("libraries")):
        try:
            libs[name] = importlib.util.find_spec(aliases.get(name, name.replace("-", "_"))) is not None
        except (ImportError, ValueError, AttributeError):
            libs[name] = False
    for name in names(required.get("env")):
        try:
            creds[name] = bool(os.environ.get(name, "").strip() or get_credential(get_layout(), name))
        except (OSError, ValueError, AttributeError, CredentialError):
            creds[name] = False
    platforms = names(required.get("platform"))
    platform_ok = not platforms or any(sys.platform.startswith(p) for p in platforms)
    status = ("unsupported_on_this_platform" if not platform_ok else
              "needs_install_and_credentials" if not all(libs.values()) and not all(creds.values()) else
              "needs_install" if not all(libs.values()) else
              "needs_credentials" if not all(creds.values()) else "requirements_satisfied")
    return {"libraries": libs, "env_required": creds, "env_optional": names(required.get("env_optional")),
            "platform_ok": platform_ok, "platform_required": platforms, "status": status}


def manifests():
    """Instance-owned manifests are data, never executable plugin imports."""
    root = get_layout().root / "plugins"
    result = []
    for file in sorted(root.glob("*/plugin.yaml"))[:128]:
        try:
            if file.stat().st_size > 100000:
                continue
            data = yaml.safe_load(file.read_text())
            if isinstance(data, dict):
                name = data.get("name")
                result.append({**data, "name": name if isinstance(name, str) and name else file.parent.name})
        except (OSError, ValueError, yaml.YAMLError):
            continue
    return result


def module_rows():
    from jaeger_os.core.modules import discover_modules
    result = []
    for spec in discover_modules().get("messaging", []):
        checks = requirements({"requires": {"libraries": spec.requires_libraries, "platform": spec.requires_platform}})
        if checks["status"] == "requirements_satisfied":
            checks["status"] = "installed_not_connected"
        result.append({"name": spec.module, "kind": "channel_module", "version": spec.version,
                       "description": f"Installed messaging module: {spec.name or spec.module}",
                       "enabled": False, "configured": False, **checks,
                       "note": "Module presence does not start a channel; configure its owning host or a supported connection."})
    return result
