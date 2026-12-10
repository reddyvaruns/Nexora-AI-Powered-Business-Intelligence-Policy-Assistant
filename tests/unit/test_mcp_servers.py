import unittest
import asyncio
import sys

from mcp import Client

from mcp_servers.productivity_server.server import mcp as productivity_mcp
from mcp_servers.rag_server.server import mcp as rag_mcp
from mcp_servers.sql_server.server import mcp as sql_mcp
from agents.productivity_agent.email.approval_store import send_approved_email
from agents.sql_agent.database_changes import execute_approved_change
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import json

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def _tool_names(self, server):
        async with Client(server, raise_exceptions=True) as client:
            result = await client.list_tools()
        return {tool.name for tool in result.tools}

    async def test_exactly_three_servers_expose_the_requested_tool_groups(self):
        rag = await self._tool_names(rag_mcp)
        sql = await self._tool_names(sql_mcp)
        productivity = await self._tool_names(productivity_mcp)

        self.assertTrue({"search_policy", "retrieve_chunks", "get_citations", "list_documents", "upload_document"} <= rag)
        self.assertTrue({"get_business_insights", "execute_read_query", "propose_risky_query", "execute_approved_query"} <= sql)
        self.assertTrue({"search_web", "extract_web_content", "summarize_sources", "draft_email", "validate_email", "send_email", "calculate", "percentage_change", "financial_calculation"} <= productivity)

    async def test_local_tools_work_without_sending_email_or_mutating_postgres(self):
        async with Client(productivity_mcp, raise_exceptions=True) as client:
            calculation = await client.call_tool("calculate", {"expression": "(12 + 8) * 2"})
            percentage = await client.call_tool(
                "percentage_change", {"old_value": 100.0, "new_value": 125.0}
            )
        self.assertTrue(calculation.content)
        self.assertTrue(percentage.content)

        async with Client(rag_mcp, raise_exceptions=True) as client:
            documents = await client.call_tool("list_documents", {})
        self.assertFalse(documents.is_error)

    def test_email_cannot_send_before_approval(self):
        with TemporaryDirectory() as directory:
            queue = Path(directory) / "email_drafts.json"
            queue.write_text(json.dumps([{"id": "draft-1", "status": "pending"}]), encoding="utf-8")
            with patch("agents.productivity_agent.email.approval_store.QUEUE", queue):
                with self.assertRaisesRegex(ValueError, "has not been approved"):
                    send_approved_email("draft-1")

    def test_sql_change_cannot_execute_before_approval_or_without_writer_url(self):
        with TemporaryDirectory() as directory:
            queue = Path(directory) / "database_changes.json"
            queue.write_text(json.dumps([{"id": "change-1", "status": "pending"}]), encoding="utf-8")
            with patch("agents.sql_agent.database_changes.QUEUE", queue):
                with patch.dict("os.environ", {"DATABASE_WRITE_URL": "", "DEMO_USERNAME": "varun_17"}):
                    with self.assertRaisesRegex(ValueError, "not been explicitly approved"):
                        execute_approved_change("change-1", "varun_17")
                    queue.write_text(json.dumps([{"id": "change-1", "status": "approved"}]), encoding="utf-8")
                    with self.assertRaisesRegex(RuntimeError, "DATABASE_WRITE_URL is not configured"):
                        execute_approved_change("change-1", "varun_17")
