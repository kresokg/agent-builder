"""Connect to local MCP servers over stdio and expose their tools as agentb Tools."""

from __future__ import annotations

import sys
from pathlib import Path
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from .config import MCPServerConfig
from .tools import Tool, ToolError, _truncate


def _result_to_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
        else:
            parts.append(f"[{getattr(block, 'type', 'content')} omitted]")
    structured = getattr(result, "structured_content", None)
    if not parts and structured is not None:
        parts.append(str(structured))
    return _truncate("\n".join(parts) or "(no output)")


class MCPConnections:
    """Async context manager that starts every configured server and collects its tools."""

    def __init__(self, servers: list[MCPServerConfig], base_dir: Path | None = None):
        self.servers = servers
        # Servers start in the folder holding the agent YAML, so relative script paths work.
        self.base_dir = base_dir or Path.cwd()
        self.tools: dict[str, Tool] = {}
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "MCPConnections":
        try:
            for server in self.servers:
                await self._connect(server)
        except BaseException:
            await self._stack.aclose()
            raise
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def _connect(self, server: MCPServerConfig) -> None:
        # `python` means the interpreter running agentb, so servers see the same packages.
        command = sys.executable if server.command in {"python", "python3"} else server.command
        params = StdioServerParameters(
            command=command,
            cwd=self.base_dir,
            args=server.args,
            env=server.env,
        )
        read, write = await self._stack.enter_async_context(stdio_client(params))
        session = await self._stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = await session.list_tools()
        for t in listed.tools:
            if server.include and t.name not in server.include:
                continue
            full_name = f"{server.name}__{t.name}"[:64]
            if full_name in self.tools:
                raise ValueError(f"duplicate MCP tool name: {full_name}")
            self.tools[full_name] = Tool(
                name=full_name,
                description=(t.description or t.title or t.name)[:1024],
                input_schema=t.input_schema or {"type": "object", "properties": {}},
                run=self._caller(session, t.name),
            )

    @staticmethod
    def _caller(session: ClientSession, tool_name: str):
        async def run(args: dict[str, Any]) -> str:
            result = await session.call_tool(tool_name, args)
            text = _result_to_text(result)
            if getattr(result, "is_error", False):
                raise ToolError(text)
            return text

        return run
