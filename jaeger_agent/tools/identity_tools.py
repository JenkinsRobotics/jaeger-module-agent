"""Self-update tools — let the agent edit its OWN identity.

Who the agent is lives in two files at the instance root:
  • identity.yaml — structured facts (name, role). Code keys off these:
    the system-prompt header, the voice wake word, the TTS voice.
  • soul.md       — free-form prose: character, values, voice, the
    agent's own narrative of who it is.

Both sit OUTSIDE the skills/ sandbox, so the ordinary write_file tool
cannot reach them — which is exactly why a small model asked to "update
your name" once fell back to misusing remember(). These two tools close
that gap. The runtime refreshes names between turns without dropping history.
Embedders may provide a refresh callback for persona notes.
"""

from __future__ import annotations

from typing import Any

from jaeger_agent.core.workspace import _require_layout
from jaeger_os.core.safety.permissions import PermissionTier, requires_tier
from jaeger_agent.util.tool_permissions import register_guarded_tool


_ILLEGAL_NAME_CHARS = set('/\\:*?"<>|')
_SOUL_HEADER = (
    "<!-- soul.md — who this instance is: character, values, voice.\n"
    "     The agent maintains this via update_soul; the user may edit it\n"
    "     freely too. Loaded into the system prompt at startup. -->\n\n"
)
_SOUL_MAX_CHARS = 8000


@requires_tier(PermissionTier.WRITE_LOCAL, skill="identity", operation="set_name", summary="change this agent's name")
def set_name(name: str) -> dict[str, Any]:
    """Change your OWN name — write it into identity.yaml.

    Use this when the user renames you ("your name is …", "I'll call you
    …", "rename yourself …"). This is your real, structured identity —
    do NOT store your own name with remember(); remember() is for facts
    about the USER. The change is live from your next turn."""
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "name is empty"}
    if len(name) > 64:
        return {"ok": False, "error": "name too long (64 character max)"}
    if _ILLEGAL_NAME_CHARS & set(name):
        return {"ok": False, "error": "name contains illegal characters"}

    try:
        layout = _require_layout()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"no active instance: {exc}"}

    from jaeger_agent.core.instance import read_yaml
    from jaeger_agent.core.host_services import service
    import yaml
    import os
    import tempfile
    try:
        ident = read_yaml(layout.identity_path)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"couldn't read identity.yaml: {exc}"}
    old = ident.get("name", "")
    ident["name"] = name
    try:
        # An embedding app owns its structured identity and hot-save semantics.
        update = service("set_name")
        if update:
            return update(name)
        fd, temp = tempfile.mkstemp(dir=layout.root, prefix=".identity-")
        try:
            with os.fdopen(fd, "w") as stream:
                yaml.safe_dump(ident, stream, allow_unicode=True)
            os.replace(temp, layout.identity_path)
        finally:
            from pathlib import Path
            Path(temp).unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"couldn't write identity.yaml: {exc}"}

    _apply_identity_change()
    return {
        "ok": True, "old_name": old, "name": name,
        "note": "Name updated in identity.yaml — effective from your next turn.",
    }


@requires_tier(PermissionTier.WRITE_LOCAL, skill="identity", operation="update_soul", summary="update this agent's persona notes")
def update_soul(content: str) -> dict[str, Any]:
    """Rewrite your soul.md — the free-form document of WHO YOU ARE:
    your character, values, voice and self-narrative.

    Pass the COMPLETE new soul text. Your current soul is already in
    your system prompt — read it, revise it, and pass the full revised
    version (this replaces the whole file). Personality and durable
    facts about YOURSELF belong here, not in remember(). The owning host
    controls when these persona notes are loaded."""
    content = (content or "").strip()
    if not content:
        return {"ok": False, "error": "soul content is empty"}
    if len(content) > _SOUL_MAX_CHARS:
        return {"ok": False,
                "error": f"soul too long ({_SOUL_MAX_CHARS} character max)"}

    try:
        layout = _require_layout()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"no active instance: {exc}"}

    soul_path = layout.root / "soul.md"
    try:
        soul_path.write_text(_SOUL_HEADER + content + "\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"couldn't write soul.md: {exc}"}

    refreshed = _apply_identity_change()
    return {
        "ok": True, "chars": len(content),
        "note": "soul.md updated." + (" Host persona refreshed." if refreshed else " Reload persona through the owning host to apply it."),
    }


def _apply_identity_change() -> bool:
    """Request an optional host refresh, without importing application internals."""
    try:
        from jaeger_agent.core.host_services import service
        refresh = service("refresh_identity")
        if refresh:
            refresh()
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


@register_guarded_tool(name="set_name", guarded=set_name, side_effect="write")
def _t_set_name(name: str) -> dict:
    """Change your OWN name. Use when the user renames you ("your
    name is …", "I'll call you …", "rename yourself"). Writes your
    real identity (identity.yaml). Do NOT use remember() for your own
    name — remember() is for facts about the USER."""
    return set_name(name=name)


@register_guarded_tool(name="update_soul", guarded=update_soul, side_effect="write")
def _t_update_soul(content: str) -> dict:
    """Rewrite your soul.md — who you are: character, values, voice,
    self-narrative. Your current soul is in your system prompt; read
    it, revise it, and pass the COMPLETE new text. Personality and
    durable facts about YOURSELF go here, not in remember()."""
    return update_soul(content=content)
