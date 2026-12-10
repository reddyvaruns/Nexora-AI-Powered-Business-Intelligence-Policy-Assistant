"""Bounded calls to Nexora's three local stdio MCP servers."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

from mcp import Client, StdioServerParameters
from monitoring.events import record_event

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SERVERS = {
    "rag": "mcp_servers.rag_server.server",
    "sql": "mcp_servers.sql_server.server",
    "productivity": "mcp_servers.productivity_server.server",
}
TOOL_TIMEOUT_SECONDS = max(1, int(os.getenv("ORCHESTRATOR_TOOL_TIMEOUT_SECONDS", "120")))


def _decode_result(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    blocks = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text is None and isinstance(item, dict):
            text = item.get("text")
        if text is not None:
            blocks.append(text)
    if len(blocks) == 1:
        # The Python MCP SDK may encode structured tool results as one JSON
        # text block instead of populating structuredContent. Decode mappings
        # and lists so callers can reliably inspect success, citations, and
        # approval IDs instead of treating a successful result as plain text.
        try:
            decoded = json.loads(blocks[0])
        except (TypeError, json.JSONDecodeError):
            return blocks[0]
        return decoded if isinstance(decoded, (dict, list)) else blocks[0]
    return blocks


async def call_mcp_tool(server: str, tool: str, arguments: dict) -> Any:
    """Launch one configured stdio server, invoke a tool, and always close it."""
    if server not in SERVERS:
        raise ValueError(f"Unknown MCP server: {server}")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", SERVERS[server]],
        env=dict(os.environ),
        cwd=PROJECT_ROOT,
    )
    started = time.perf_counter()
    try:
        async with asyncio.timeout(TOOL_TIMEOUT_SECONDS):
            async with Client(parameters, raise_exceptions=True, read_timeout_seconds=TOOL_TIMEOUT_SECONDS) as client:
                result = await client.call_tool(tool, arguments)
        if getattr(result, "isError", False):
            raise RuntimeError(str(_decode_result(result)))
        decoded = _decode_result(result)
        details = {"server": server, "tool": tool, "success": True, "duration_ms": round((time.perf_counter() - started) * 1000)}
        if isinstance(decoded, dict):
            if "success" in decoded:
                details["success"] = bool(decoded["success"])
            if isinstance(decoded.get("row_count"), int):
                details["row_count"] = decoded["row_count"]
            if isinstance(decoded.get("elapsed_ms"), int):
                details["sql_elapsed_ms"] = decoded["elapsed_ms"]
            if isinstance(decoded.get("sources"), list):
                details["citation_count"] = len(decoded["sources"])
            if isinstance(decoded.get("rows"), list):
                details["result_rows"] = len(decoded["rows"])
        elif isinstance(decoded, list):
            details["result_count"] = len(decoded)
        record_event("tool_execution", **details)
        return decoded
    except Exception as exc:
        record_event("tool_execution", server=server, tool=tool, success=False, duration_ms=round((time.perf_counter() - started) * 1000), error_type=type(exc).__name__)
        raise


def call_mcp_tool_sync(server: str, tool: str, arguments: dict) -> Any:
    """Synchronous bridge for Streamlit button actions that must use an MCP tool."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(call_mcp_tool(server, tool, arguments))
    raise RuntimeError("call_mcp_tool_sync cannot run inside an active event loop.")
