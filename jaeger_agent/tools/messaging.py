"""Messaging tools — proactively message a user, or certify an admin, on an
external channel (discord / telegram / imessage).

Migrated out of ``main.py::_register_builtins`` (tool-standardization pass).
These used to be closures in main.py; they don't actually need the LLM
``client`` — ``send_message`` talks to the messaging bridges, and
``certify_admin`` needs the layout + current session. Both now reach runtime
state through ``core.context`` accessors, so they live in ``tools/`` like
every other tool. Registered on import (see ``_register_builtins``).
"""

from __future__ import annotations

from jaeger_os.core.tools.tool_registry import register_tool_from_function
from jaeger_agent.core.workspace import get_current_session, get_layout
from jaeger_os.core.safety.permissions import PermissionTier, requires_tier


@register_tool_from_function
@requires_tier(PermissionTier.EXTERNAL_EFFECT, skill="messaging",
               operation="send_message",
               summary="send a message on an external channel")
def send_message(channel: str, recipient: str, text: str) -> dict:
    """Send a notification through a configured integration or an embedding host.

    `channel` is the saved connection name or telegram/discord/slack.
    `recipient` is an explicitly allowed chat/channel ID (or Discord user ID).
    Resolve named people before calling; never guess an ID. Scheduled prompts
    use this same tool and its normal external-action approval policy.
    """
    from jaeger_agent.core.connection_catalog import manager
    from jaeger_agent.core.host_services import service
    channel, recipient, text = channel.strip(), recipient.strip(), text.strip()
    if not channel or not recipient or not text:
        return {"sent": False, "error": "channel, recipient, and text are required"}
    connections = manager()
    matches = [c for c in connections.configs.values()
               if c.enabled and "send_message" in c.allowed_tools
               and c.transport in {"telegram", "discord", "slack"}
               and (c.name == channel or c.transport == channel)
               and (recipient in c.allowed_channels or c.transport == "discord" and recipient in c.allowed_users)]
    exact = [c for c in matches if c.name == channel]
    matches = exact or matches
    if len(matches) > 1:
        return {"sent": False, "error": "More than one connection matches; use its saved connection name"}
    if matches:
        cfg = matches[0]
        args = {"channel": recipient, "text": text}
        if cfg.transport == "discord" and recipient not in cfg.allowed_channels:
            args["recipient_kind"] = "user"
        result = connections.request(cfg.name, "send_message", args)
        return result.get("output", {"sent": False, "error": result.get("error", "Delivery failed")})
    bridge = service("send_message")
    if bridge:
        return bridge(channel, recipient, text)
    return {"sent": False, "error": "No enabled connection grants this recipient. Configure it in Settings → Plugins & integrations."}


@register_tool_from_function
def certify_admin(channel: str, identifier: str) -> dict:
    """Certify a remote messaging account as the OWNER (admin) — e.g.
    certify_admin("telegram", "8777030623") or ("discord", "<user id>").

    ADMIN-ONLY: this only works when YOU run it from an admin context (the
    desktop / TUI, or an already-certified account). A stranger on the bot
    CANNOT self-certify — it's denied for non-admin sessions. After this,
    that account gets slash commands + approvals + higher-tier actions;
    everyone else stays conversation-only. Stores the id in the channel's
    <CHANNEL>_ADMIN_IDS credential. Returns {ok, channel, admins}."""
    cur = get_current_session()
    from jaeger_os.core.safety.session_trust import is_admin_session, mark_session
    if not is_admin_session(cur):
        return {"ok": False, "error": "not authorized — only the owner (an admin "
                                      "session) can certify admins"}
    ch = (channel or "").strip().lower()
    if ch not in ("telegram", "discord", "imessage"):
        return {"ok": False, "error": f"unknown channel {ch!r} (telegram/discord/imessage)"}
    ident = (identifier or "").strip()
    if not ident:
        return {"ok": False, "error": "identifier required (the account id / handle)"}
    layout = get_layout()
    cred = f"{ch.upper()}_ADMIN_IDS"
    from jaeger_agent.core import credentials as creds
    try:
        existing = creds.get_credential(layout, cred)
    except Exception:  # noqa: BLE001 — not set yet
        existing = ""
    ids = {x.strip() for x in existing.split(",") if x.strip()}
    ids.add(ident)
    creds.set_credential(layout, cred, ",".join(sorted(ids)))
    mark_session(f"{ch}:{ident}", True)   # instant effect for a live session
    # Also record the owner in the person index (one source of truth).
    try:
        from jaeger_ai.core import people
        people.upsert_person(layout, name="Owner",
                             access="admin", channel=ch, handle=ident)
    except Exception:  # noqa: BLE001 — best-effort
        pass
    return {"ok": True, "channel": ch, "admins": sorted(ids)}
