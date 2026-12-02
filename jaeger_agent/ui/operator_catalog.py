"""Catalog operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
import importlib.metadata
import os
from pathlib import Path
import shutil

def tools(self):
    from jaeger_os.core.tools.tool_registry import get_tools
    from .tool_catalog import catalog_order, display_category
    tools = list(get_tools()) + self.integrations.tools()
    if self.runtime and self.runtime.helpers:
        parent = self.runtime._sessions.get(self.session)
        if parent is not None:
            tools += self.runtime.helpers.tools(self.session, parent)
    # Match DefaultAgentRuntime: session helpers override legacy registry entries.
    tools = list({tool.name: tool for tool in tools}.values())
    disabled = set(self.settings.agent.disabled_tools)
    return [{"name": t.name, "description": t.description, "category": t.toolset or "general",
             "display_category": display_category(t.name, t.toolset),
             "side_effect": t.side_effect or "unclassified", "permission": t.permission_tier,
             "available": t.is_available(), "enabled": t.name not in disabled and self.settings.agent.tools_enabled
             and (not self.settings.agent.read_only_tools or t.side_effect == "read")}
            for t in sorted(tools, key=catalog_order)]


def skills(self):
    from ..skill_registry.playbook_skills import discover_playbooks
    return [{"name": s.name, "description": s.description, "category": s.category,
             "origin": s.origin, "path": str(s.path)} for s in discover_playbooks()]


def save_skill(self, name, content):
    import re
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name) or not isinstance(content, str) or not 1 <= len(content) <= 50000:
        raise ValueError("Use a short skill name and 1–50000 characters of Markdown")
    folder = self.layout.skills_dir / name
    if folder.is_symlink():
        raise ValueError("Cannot overwrite a linked skill")
    folder.mkdir(exist_ok=True)
    target = folder / "SKILL.md"
    if target.is_symlink():
        raise ValueError("Cannot overwrite a linked skill")
    if (folder / ".origin").is_symlink():
        raise ValueError("Cannot overwrite linked skill provenance")
    target.write_text(content)
    (folder / ".origin").write_text("user")
    return {"ok": True}


def models(self, remote=False):
    models = []
    from ..core.policy import LLMS
    seen = set()
    for choice in LLMS.values():
        if choice.present and str(choice.path) not in seen:
            models.append({"id": choice.path.stem, "path": str(choice.path), "source": "local"})
            seen.add(str(choice.path))
    for path in sorted((Path.home() / ".cache/jaeger/models").glob("*.gguf")):
        if str(path) not in seen:
            models.append({"id": path.stem, "path": str(path), "source": "local"})
    if remote:
        import requests
        from ..core.runtime import _DEFAULT_KEY_ENV
        cfg = self.settings.agent
        base = cfg.base_url or {"ollama": "http://127.0.0.1:11434/v1", "lmstudio": "http://127.0.0.1:1234/v1",
                               "openai": "https://api.openai.com/v1"}.get(cfg.provider)
        if not base:
            raise ValueError("Set an OpenAI-compatible endpoint to discover its models")
        key = os.environ.get(cfg.api_key_env or _DEFAULT_KEY_ENV.get(cfg.provider, ""), "")
        response = requests.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=8)
        response.raise_for_status()
        models += [{"id": m["id"], "source": "provider"} for m in response.json().get("data", [])]
    return models


def device(self):
    import platform
    modules = []
    for name in ("jaeger-agent", "jaeger-os", "jaeger-kokoro-tts", "jaeger-whisper-stt", "jaeger-animation"):
        try:
            version = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            version = None
        modules.append({"name": name, "version": version, "installed": version is not None})
    result = {"hostname": platform.node(), "platform": platform.platform(), "machine": platform.machine(),
              "disk_free_gb": round(shutil.disk_usage(self.root).free / 1024**3, 1), "modules": modules,
              "capabilities": self.device_source(), "state_dir": str(self.root), "audio_devices": []}
    from .telemetry import sample
    result.update(sample())
    from .system_monitor import sample as system_sample
    result.update(system_sample())
    disk = shutil.disk_usage(self.root)
    result.update(disk_total_gb=round(disk.total / 1024**3, 1),
                  disk_used_gb=round(disk.used / 1024**3, 1),
                  disk_percent=round(disk.used / disk.total * 100, 1) if disk.total else None)
    try:
        import sounddevice
        result["audio_devices"] = [{"id": i, "name": d["name"], "inputs": d["max_input_channels"],
                                    "outputs": d["max_output_channels"]} for i, d in enumerate(sounddevice.query_devices())]
    except Exception:
        pass
    return result
