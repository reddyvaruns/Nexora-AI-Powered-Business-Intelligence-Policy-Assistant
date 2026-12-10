import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from agents.orchestrator.graph import OrchestrationState, _email_draft, _email_send, _policy


class OrchestratorToolStatusTests(unittest.TestCase):
    def test_policy_invalid_result_is_failed(self):
        state: OrchestrationState = {"query": "What is the leave policy?"}
        with patch("agents.orchestrator.graph.call_mcp_tool", new=AsyncMock(return_value={"success": False})):
            result = asyncio.run(_policy(state))
        self.assertEqual(result["execution_status"], "failed")

    def test_email_draft_result_without_approval_id_is_failed(self):
        state: OrchestrationState = {"query": "Draft an email to person@example.com about the meeting."}
        with patch("agents.orchestrator.graph.call_mcp_tool", new=AsyncMock(return_value="Draft was not queued.")):
            result = asyncio.run(_email_draft(state))
        self.assertEqual(result["execution_status"], "failed")
        self.assertIn("No email was sent", result["final_response"])

    def test_dry_run_email_is_not_reported_as_sent(self):
        state: OrchestrationState = {"query": "Send email approval " + "a" * 32}
        with patch("agents.orchestrator.graph.call_mcp_tool", new=AsyncMock(return_value={"status": "dry_run"})):
            result = asyncio.run(_email_send(state))
        self.assertEqual(result["execution_status"], "partial")
        self.assertIn("not confirmed as sent", result["final_response"])


if __name__ == "__main__":
    unittest.main()
