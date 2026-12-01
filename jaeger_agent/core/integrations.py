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
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator
from jaeger_os.core.tools.tool_schema import ToolDef


class Integration(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,47}$")
    url: str
    token_env: str = Field(default="", pattern=r"^$|^[A-Za-z_][A-Za-z0-9_]*$")
    enabled: bool = False
    allowed_tools: list[str] = Field(default_factory=list)
    timeout_s: float = Field(default=20, ge=1, le=120)

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("Use an HTTP(S) MCP endpoint without embedded credentials")
        return value


class Integrations:
    def __init__(self, configs=()):
        self.configs = {c.name: c for c in configs}
        self.health: dict[str, dict] = {}

    async def _request(self, cfg, tool=None, arguments=None):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client
        headers = {}
        if cfg.token_env:
            token = os.environ.get(cfg.token_env)
            if not token:
                raise ValueError(f"Credential environment variable {cfg.token_env} is not set")
            headers["Authorization"] = f"Bearer {token}"
        async with asyncio.timeout(cfg.timeout_s):
            async with streamablehttp_client(cfg.url, headers=headers) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    if tool is None:
                        tools, cursor = [], None
                        for _ in range(10):
                            page = await session.list_tools(cursor=cursor)
                            tools += [{"name": t.name, "description": t.description or "", "schema": t.inputSchema} for t in page.tools]
                            cursor = page.nextCursor
                            if not cursor:
                                return {"ok": True, "tools": tools}
                        raise ValueError("MCP catalog exceeded 10 pages")
                    result = await session.call_tool(tool, arguments or {})
                    parts = [getattr(c, "text", "[non-text content]") for c in result.content]
                    return {"ok": not result.isError, "output": "\n".join(parts)[:48000]}

    def request(self, name, tool=None, arguments=None):
        cfg = self.configs.get(name)
        if cfg is None:
            raise ValueError("Unknown integration")
        if tool is not None and (not cfg.enabled or tool not in cfg.allowed_tools):
            return {"ok": False, "error": "Tool has no operator grant", "retryable": False}
        try:
            result = asyncio.run(self._request(cfg, tool, arguments))
            self.health[name] = {"connected": True, "error": None}
            secret = os.environ.get(cfg.token_env, "") if cfg.token_env else ""
            if secret:
                result = json.loads(json.dumps(result).replace(json.dumps(secret)[1:-1], "[redacted]"))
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

    def tools(self):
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
            return result
        return [
            ToolDef("integration_tools", "List granted MCP tool schemas for a configured server.", CatalogArgs,
                    catalog, side_effect="read"),
            ToolDef("integration_call", "Call an operator-granted MCP tool using its discovered schema.", CallArgs,
                    lambda server, tool, arguments: self.request(server, tool, arguments), side_effect="external"),
        ] if any(c.enabled for c in self.configs.values()) else []
