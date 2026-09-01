"""
A small multi-server MCP client.

Spawns each agent (Data, Feature, Model, Backtest, Risk) as its own MCP
server subprocess over stdio, discovers each server's tools, and exposes
one flat, prefixed tool namespace (``data.get_ohlcv``,
``model.train_model``, ...) to the Orchestrator -- so the Orchestrator
doesn't need to know which physical process a tool lives on, only its name.

This mirrors how you'd talk to several real MCP servers in production; the
only thing that would change deploying this for real is *how* each server
is launched (subprocess over stdio here; could be a persistent HTTP/SSE
MCP server instead).
"""
from __future__ import annotations

import json
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from quantdesk.utils.logging import get_logger

log = get_logger(__name__)

# Each agent server, launched as `python -m <module>`.
AGENT_SERVERS: dict[str, str] = {
    "data": "quantdesk.data_agent.server",
    "feature": "quantdesk.feature_agent.server",
    "model": "quantdesk.model_agent.server",
    "backtest": "quantdesk.backtest_agent.server",
    "risk": "quantdesk.risk_agent.server",
}


@dataclass
class ToolHandle:
    namespaced_name: str  # e.g. "data.get_ohlcv"
    server: str
    tool_name: str
    description: str
    input_schema: dict


class MultiServerMCPClient:
    """Owns a ClientSession per agent server and routes calls by prefixed name."""

    def __init__(self, servers: dict[str, str] | None = None):
        self.servers = servers or AGENT_SERVERS
        self._stack = AsyncExitStack()
        self._sessions: dict[str, ClientSession] = {}
        self.tools: dict[str, ToolHandle] = {}

    async def __aenter__(self) -> "MultiServerMCPClient":
        for server_name, module in self.servers.items():
            params = StdioServerParameters(command="python", args=["-m", module])
            read, write = await self._stack.enter_async_context(stdio_client(params))
            session = await self._stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            self._sessions[server_name] = session

            listed = await session.list_tools()
            for tool in listed.tools:
                handle = ToolHandle(
                    namespaced_name=f"{server_name}.{tool.name}",
                    server=server_name,
                    tool_name=tool.name,
                    description=tool.description or "",
                    input_schema=tool.inputSchema or {"type": "object", "properties": {}},
                )
                self.tools[handle.namespaced_name] = handle
            log.info("Connected to %s agent: %d tools discovered", server_name, len(listed.tools))
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._stack.aclose()

    def anthropic_tool_defs(self) -> list[dict]:
        """Convert discovered MCP tools into Anthropic Messages API tool defs."""
        return [
            {
                "name": handle.namespaced_name,
                "description": handle.description,
                "input_schema": handle.input_schema,
            }
            for handle in self.tools.values()
        ]

    async def call(self, namespaced_name: str, arguments: dict[str, Any]) -> str:
        handle = self.tools.get(namespaced_name)
        if handle is None:
            return json.dumps({"error": f"unknown tool '{namespaced_name}'"})
        session = self._sessions[handle.server]
        result = await session.call_tool(handle.tool_name, arguments)
        # MCP tool results are a list of content blocks; agents in this repo
        # only ever return a single text block containing a JSON string.
        texts = [block.text for block in result.content if getattr(block, "type", None) == "text"]
        return "\n".join(texts) if texts else json.dumps({"error": "empty tool result"})
