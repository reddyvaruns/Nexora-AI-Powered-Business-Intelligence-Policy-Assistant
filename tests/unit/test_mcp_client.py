import unittest
from types import SimpleNamespace

from agents.orchestrator.mcp_client import _decode_result


class MCPClientTests(unittest.TestCase):
    def test_json_text_blocks_are_decoded_to_structured_results(self):
        result = SimpleNamespace(
            structuredContent=None,
            content=[SimpleNamespace(text='{"success": true, "rows": []}')],
        )
        self.assertEqual(_decode_result(result), {"success": True, "rows": []})

    def test_plain_text_blocks_remain_plain_text(self):
        result = SimpleNamespace(
            structuredContent=None,
            content=[SimpleNamespace(text="3 + 4 = 7")],
        )
        self.assertEqual(_decode_result(result), "3 + 4 = 7")

    def test_sdk_structured_content_takes_precedence(self):
        structured = {"approval_id": "draft-1", "status": "pending"}
        result = SimpleNamespace(structuredContent=structured, content=[])
        self.assertIs(_decode_result(result), structured)


if __name__ == "__main__":
    unittest.main()
