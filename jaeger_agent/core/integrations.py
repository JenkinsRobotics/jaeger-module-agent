"""Optional MCP connections with operator-owned tool grants.

Uses the same SDK transport as JaegerAI, adapted to JaegerAgent ToolDef.
A session's async contexts are opened and closed in the same task. Merely
discovering a server never authorizes its tools or launches another agent.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from pydantic import BaseModel, Field
from jaeger_os.core.tools.tool_schema import ToolDef


from .connection_config import Integration as Integration


class Integrations:
    def __init__(self, configs=()):
        self.configs = {c.name: c for c in configs}
        self.health: dict[str, dict] = {}

    async def _request(self, cfg, tool=None, arguments=None):
        if cfg.transport in {"homeassistant", "fal"}:
            from .creative_home_transport import request
            return await asyncio.to_thread(request, cfg, tool, arguments)
        if cfg.transport == "telegram":
            from .telegram_transport import request
            return await asyncio.to_thread(request, cfg, tool, arguments)
        if cfg.transport in {"discord", "slack"}:
            from .messaging_transport import request

            return await asyncio.to_thread(request, cfg, tool, arguments)
        from .mcp_transport import request

        return await request(cfg, tool, arguments)

    def request(self, name, tool=None, arguments=None):
        cfg = self.configs.get(name)
        if cfg is None:
            raise ValueError("Unknown integration")
        if tool is not None and (not cfg.enabled or tool not in cfg.allowed_tools):
            return {"ok": False, "error": "Tool has no operator grant", "retryable": False}
        try:
            result = asyncio.run(self._request(cfg, tool, arguments))
            self.health[name] = {"connected": bool(result.get("ok")), "error": result.get("error")}
            secret = os.environ.get(cfg.token_env, "") if cfg.token_env else ""
            if secret:
                result = json.loads(
                    json.dumps(result).replace(json.dumps(secret)[1:-1], "[redacted]")
                )
            return result
        except ImportError:
            error = "MCP support is not installed; install jaeger-agent[mcp]"
        except Exception as exc:
            error = str(exc)[:500] or type(exc).__name__
            secret = os.environ.get(cfg.token_env, "") if cfg.token_env else ""
            if secret:
                error = error.replace(secret, "[redacted]")
        self.health[name] = {"connected": False, "error": error}
        return {"ok": False, "error": error}

    def robot_tools(self):
        """A robot's capability server (a connection whose preset is "robot") gives the agent one tool per granted
        capability, named <robot>_<capability>: a robot's abilities are its own tools, not entries behind
        integration_call. The operator's grant is the permission and the robot's server gates every call (its mode,
        its emergency stop, its limits); the agent's paused and read-only modes still hold."""
        out = []
        for cfg in self.configs.values():
            if cfg.enabled and cfg.preset == "robot":
                listed = self.request(cfg.name)
                out += [self._robot_tool(cfg.name, t) for t in (listed.get("tools") or []) if t["name"] in cfg.allowed_tools]
        return out

    def _robot_tool(self, server, tool):
        from typing import Literal
        from pydantic import create_model
        schema, kinds = tool.get("schema") or {}, {"string": str, "number": float, "integer": int, "boolean": bool}
        required = set(schema.get("required") or [])
        fields = {key: (Literal[tuple(p["enum"])] if p.get("enum") else kinds.get(p.get("type"), Any),
                        ... if key in required else Field(p.get("default"), description=p.get("description")))
                  for key, p in (schema.get("properties") or {}).items()}
        args = create_model(f"{server}_{tool['name']}_args", **fields)
        read = bool(tool.get("read_only"))

        def run(**arguments):
            from jaeger_os.core.safety.permissions import PolicyMode, current_policy
            if not read and current_policy().mode != PolicyMode.NORMAL:
                return {"ok": False, "error": "The agent is paused or read-only", "retryable": False}
            return self.request(server, tool["name"], {k: v for k, v in arguments.items() if v is not None})

        return ToolDef(f"{server}_{tool['name']}", tool.get("description") or tool["name"], args, run,
                       side_effect="read" if read else "hardware")

    def tools(self):
        class ListArgs(BaseModel):
            pass

        class CatalogArgs(BaseModel):
            server: str

        class CallArgs(BaseModel):
            server: str
            tool: str
            arguments: dict[str, Any] = Field(default_factory=dict)

        def catalog(server):
            cfg = self.configs.get(server)
            if not cfg or not cfg.enabled:
                return {"ok": False, "error": "Integration is disabled"}
            result = self.request(server)
            if result.get("ok"):
                result["tools"] = [t for t in result["tools"] if t["name"] in cfg.allowed_tools]
                if cfg.transport in {"homeassistant", "fal"}:
                    result["allowed_targets"] = list(cfg.allowed_targets)
                    result["allowed_services"] = list(cfg.allowed_services)
                if cfg.transport in {"discord", "telegram", "slack"}:
                    result["allowed_channels"] = list(cfg.allowed_channels)
                    result["allowed_users"] = list(cfg.allowed_users)
            return result

        def call(server, tool, arguments):
            cfg = self.configs.get(server)
            if not cfg or not cfg.enabled or tool not in cfg.allowed_tools:
                return {"ok": False, "error": "Tool has no operator grant", "retryable": False}
            from jaeger_os.core.safety.permissions import (
                current_policy,
                PermissionRequest,
                PermissionTier,
            )

            summary = json.dumps(arguments, ensure_ascii=False)
            if len(summary) > 16000:
                raise ValueError("Integration arguments exceed the review limit")
            secret = os.environ.get(cfg.token_env, "") if cfg.token_env else ""
            if secret:
                summary = summary.replace(secret, "[redacted]")
            current_policy().check(
                PermissionRequest(PermissionTier.EXTERNAL_EFFECT, server, tool, summary)
            )
            return self.request(server, tool, arguments)

        messaging = []
        if any(c.enabled and c.transport in {"telegram", "discord", "slack"} and "send_message" in c.allowed_tools for c in self.configs.values()):
            from ..tools.messaging import send_message
            class SendArgs(BaseModel):
                channel: str
                recipient: str
                text: str
            messaging = [ToolDef("send_message", "Send a notification using a configured connection name or transport and an allowed chat/channel/user ID.", SendArgs, send_message, side_effect="external", permission_tier="EXTERNAL_EFFECT")]
        return (
            [
                ToolDef(
                    "list_integrations",
                    "List configured integration names, transports and operator-granted tools; never returns credentials.",
                    ListArgs,
                    lambda: [
                        {
                            "name": c.name,
                            "transport": c.transport,
                            "enabled": c.enabled,
                            "allowed_tools": c.allowed_tools,
                        }
                        for c in self.configs.values()
                    ],
                    side_effect="read",
                ),
                ToolDef(
                    "integration_tools",
                    "List granted tool schemas for a configured connection.",
                    CatalogArgs,
                    catalog,
                    side_effect="read",
                ),
                ToolDef(
                    "integration_call",
                    "Call an operator-granted integration tool using its discovered schema.",
                    CallArgs,
                    call,
                    side_effect="external",
                    permission_tier="EXTERNAL_EFFECT",
                ),
            ] + messaging + self.robot_tools()
            if any(c.enabled for c in self.configs.values())
            else []
        )
