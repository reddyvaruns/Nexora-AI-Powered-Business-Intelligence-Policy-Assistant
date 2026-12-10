import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from agents.orchestrator.graph import arun_query
from agents.orchestrator.intent import classify_intent

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class OrchestratorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tempdir = TemporaryDirectory()
        self.event_patch = patch("monitoring.events.EVENT_LOG", Path(self.tempdir.name) / "events.jsonl")
        self.event_patch.start()

    def tearDown(self):
        self.event_patch.stop()
        self.tempdir.cleanup()

    def test_intents_route_to_expected_agents(self):
        self.assertEqual(classify_intent("What does the leave policy say?").name, "policy")
        self.assertEqual(classify_intent("Compare product sales revenue").name, "business_intelligence")
        self.assertEqual(classify_intent("Give me top 10 products details").name, "business_intelligence")
        self.assertEqual(classify_intent("Draft an email to person@example.com reporting the top 10 products").name, "business_email")
        self.assertEqual(classify_intent("Calculate 10 percent of 200").name, "calculation")
        self.assertEqual(classify_intent("Compare sales and policy benefits").name, "combined")
        self.assertEqual(classify_intent("Search the web for latest sales tax rules").name, "web_research")
        self.assertEqual(classify_intent("Draft an email to person@example.com about the project update").name, "email_draft")
        self.assertEqual(classify_intent("Delete the lowest generated product in terms of money").name, "database_change")
        self.assertEqual(classify_intent("I want to update the customer's address").name, "database_change")

    async def test_calculation_is_routed_through_productivity_mcp_client(self):
        mocked = AsyncMock(return_value="3 + 4 = 7")
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked):
            result = await arun_query("Calculate 3 + 4")
        mocked.assert_awaited_once_with("productivity", "calculate", {"expression": "3 + 4"})
        self.assertEqual(result["execution_status"], "completed")
        self.assertEqual(result["final_response"], "3 + 4 = 7")

    async def test_business_intelligence_intent_maps_to_graph_node(self):
        mocked = AsyncMock(return_value={"success": True, "insights": "Revenue summary."})
        report = AsyncMock(return_value={"report_id": "report-1", "pdf_path": "report.pdf", "excel_path": "report.xlsx"})
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked), patch("agents.orchestrator.graph._create_business_report", report):
            result = await arun_query("Compare product sales revenue")
        mocked.assert_awaited_once_with("sql", "get_business_insights", {"question": "Compare product sales revenue"})
        self.assertEqual(result["intent"], "business")
        self.assertEqual(result["execution_status"], "completed")

    async def test_business_and_policy_questions_run_both_mcp_routes(self):
        mocked = AsyncMock(side_effect=[
            {"answer": "Policy evidence [1].", "sources": [{"source": "Handbook.pdf", "page": 2}]},
            {"success": True, "insights": "Revenue increased."},
        ])
        report = AsyncMock(return_value={"report_id": "report-2", "pdf_path": "report.pdf", "excel_path": "report.xlsx"})
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked), patch("agents.orchestrator.graph._create_business_report", report):
            result = await arun_query("Compare sales revenue with the company travel policy")
        self.assertEqual(mocked.await_count, 2)
        self.assertEqual(result["execution_status"], "completed")
        self.assertEqual(len(result["citations"]), 1)
        self.assertIn("Revenue increased", result["final_response"])

    async def test_business_email_creates_report_and_passes_it_as_attachments(self):
        mocked = AsyncMock(side_effect=[
            {"success": True, "insights": "Top products ranked by revenue.", "sql": "SELECT product_name, revenue FROM public.fact_sales", "rows": []},
            {"approval_id": "draft-1", "status": "pending", "subject": "Product report", "body": "Please see attached."},
        ])
        report = AsyncMock(return_value={"report_id": "report-3", "pdf_path": "report.pdf", "excel_path": "report.xlsx"})
        query = "Draft an email to person@example.com reporting the top 10 products."
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked), patch("agents.orchestrator.graph._create_business_report", report):
            result = await arun_query(query)
        self.assertEqual(result.get("intent"), "business_email", result)
        self.assertEqual(result.get("execution_status"), "awaiting_approval", result)
        report.assert_awaited_once()
        self.assertEqual(mocked.await_count, 2)
        self.assertEqual(mocked.await_args_list[1].args[0:2], ("productivity", "draft_email"))
        self.assertEqual(mocked.await_args_list[1].args[2]["attachments"], ["report.pdf", "report.xlsx"])
        self.assertIn("Review the complete draft", result["final_response"])

    async def test_combined_route_marks_tool_level_sql_failure_partial(self):
        mocked = AsyncMock(side_effect=[
            {"answer": "Policy evidence [1].", "sources": [{"source": "Handbook.pdf", "page": 2}]},
            {"success": False, "error": "No matching data."},
        ])
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked):
            result = await arun_query("Compare sales revenue with the company travel policy")
        self.assertEqual(result["execution_status"], "partial")
        self.assertIn("unsuccessful", result["error"])

    async def test_email_drafting_without_recipient_waits_for_input(self):
        mocked = AsyncMock()
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked):
            result = await arun_query("Draft an email about the project update")
        mocked.assert_not_awaited()
        self.assertEqual(result["execution_status"], "awaiting_input")

    async def test_email_draft_non_mapping_result_is_not_reported_as_created(self):
        mocked = AsyncMock(return_value="Draft was queued.")
        with patch("agents.orchestrator.graph.call_mcp_tool", mocked):
            result = await arun_query("Draft an email to person@example.com about a meeting")
        self.assertEqual(result["execution_status"], "failed")
        self.assertIn("couldn't confirm creation", result["final_response"])

    async def test_general_agent_uses_recent_conversation_memory(self):
        class Response:
            content = "Your name is Praveen Reddy."
            usage_metadata = None

        llm = type("FakeLLM", (), {"invoke": lambda _self, messages: (setattr(self, "seen_messages", messages) or Response())})()
        with patch("agents.orchestrator.graph.get_llm", return_value=llm):
            result = await arun_query(
                "What's my name?",
                history=[{"role": "user", "content": "My name is Praveen Reddy"}],
            )
        self.assertIn("Praveen Reddy", result["final_response"])
        self.assertTrue(any(getattr(message, "content", "") == "My name is Praveen Reddy" for message in self.seen_messages))

    async def test_empty_and_oversized_requests_are_rejected(self):
        empty = await arun_query(" ")
        oversized = await arun_query("x" * 4001)
        self.assertEqual(empty["execution_status"], "failed")
        self.assertEqual(oversized["execution_status"], "failed")


if __name__ == "__main__":
    unittest.main()
