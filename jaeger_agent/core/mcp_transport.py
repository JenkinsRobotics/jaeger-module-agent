"""SDK transport lifecycle; contexts enter and leave in the same async task."""

import asyncio
import os
from contextlib import AsyncExitStack


async def request(cfg, tool=None, arguments=None):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    token = os.environ.get(cfg.token_env, "") if cfg.token_env else ""
    if cfg.token_env and not token:
        raise ValueError(f"Credential environment variable {cfg.token_env} is not set")
    async with asyncio.timeout(cfg.timeout_s), AsyncExitStack() as stack:
        if cfg.transport == "stdio":
            # Pass only normal process discovery variables and this connection's
            # explicit credential; never every key in the agent's environment.
            env = {
                k: os.environ[k]
                for k in ("PATH", "HOME", "TMPDIR", "LANG", "SYSTEMROOT")
                if k in os.environ
            }
            if cfg.token_env:
                env[cfg.token_env] = token
            errlog = stack.enter_context(open(os.devnull, "w"))
            read, write = await stack.enter_async_context(
                stdio_client(
                    StdioServerParameters(command=cfg.command, args=cfg.args, env=env),
                    errlog=errlog,
                )
            )
        else:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            read, write, _ = await stack.enter_async_context(
                streamablehttp_client(cfg.url, headers=headers)
            )
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        if tool is None:
            tools, cursor = [], None
            for _ in range(10):
                page = await session.list_tools(cursor=cursor)
                tools += [
                    {"name": t.name, "description": t.description or "", "schema": t.inputSchema,
                     "read_only": bool(t.annotations and t.annotations.readOnlyHint)}
                    for t in page.tools
                ]
                cursor = page.nextCursor
                if not cursor:
                    return {"ok": True, "tools": tools}
            raise ValueError("MCP catalog exceeded 10 pages")
        result = await session.call_tool(tool, arguments or {})
        from .mcp_content import render_content

        output = render_content(result.content, server=cfg.name)
        return {"ok": not result.isError, "output": output[:48000]}
