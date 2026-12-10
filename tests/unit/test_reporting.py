import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from services.reporting.report_builder import (
    ReportValidationError,
    generate_report,
    list_reports,
    prepare_report,
)


def _trace():
    return {
        "query": "Which product sold the most?",
        "conversation_id": "conversation-1",
        "intent": "business_intelligence",
        "execution_status": "completed",
        "final_response": "A led sales.",
        "tool_results": {
            "sql": {
                "success": True,
                "sql": "SELECT product, SUM(quantity) AS units FROM public.fact_sales GROUP BY product",
                "row_count": 2,
                "truncated": False,
                "columns": ["product", "units"],
                "rows": [{"product": "A", "units": 125}, {"product": "B", "units": 50}],
                "analysis": {"rows": 2, "numeric": {"units": {"max": 125, "min": 50}}},
                "insights": "- A sold 125 units.\n- B sold 3% more.",
            }
        },
        "citations": [],
    }


class ReportBuilderTests(unittest.TestCase):
    def test_numeric_findings_are_checked_against_sql_evidence(self):
        report = prepare_report(_trace())
        self.assertIn("A sold 125 units", report["key_findings"])
        self.assertNotIn("B sold 3% more", report["key_findings"])
        self.assertFalse(report["numeric_claims_verified"])
        self.assertTrue(report["warnings"])
        self.assertIn("Review A", report["recommendations"])
        self.assertIn("does not establish its cause", report["recommendations"])
        self.assertEqual(report["rows"][0]["units"], 125)

    def test_policy_citations_must_match_retrieved_metadata(self):
        trace = _trace()
        trace["tool_results"]["rag"] = {"answer": "The policy says X [2].", "sources": [{"source": "Handbook.pdf", "page": 4, "citation_index": 1}]}
        trace["citations"] = trace["tool_results"]["rag"]["sources"]
        with self.assertRaisesRegex(ReportValidationError, r"citation\(s\) \[2\]"):
            prepare_report(trace)

    def test_valid_policy_citations_are_copied_to_the_report(self):
        trace = _trace()
        citation = {"source": "Handbook.pdf", "page": 4, "citation_index": 1}
        trace["tool_results"]["rag"] = {"answer": "See the policy [1].", "sources": [citation]}
        trace["citations"] = [citation]
        report = prepare_report(trace)
        self.assertEqual(report["citations"][0]["source"], "Handbook.pdf")
        self.assertIn("policy [1]", report["policy_summary"])

    def test_incomplete_or_failed_results_are_rejected(self):
        trace = _trace()
        trace["execution_status"] = "awaiting_approval"
        with self.assertRaises(ReportValidationError):
            prepare_report(trace)
        trace = _trace()
        trace["tool_results"]["sql"]["success"] = False
        with self.assertRaisesRegex(ReportValidationError, "successful validated SQL"):
            prepare_report(trace)

    def test_business_email_report_accepts_successful_sql_with_pending_draft(self):
        trace = _trace()
        trace["execution_status"] = "awaiting_approval"
        trace["tool_results"]["email"] = {"approval_id": "draft-1", "status": "pending"}
        report = prepare_report(trace)
        self.assertEqual(report["business_question"], "Which product sold the most?")
        self.assertIn("A sold 125 units", report["key_findings"])

    def test_generates_pdf_excel_preview_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            history = Path(folder) / "report_history.jsonl"
            output = Path(folder) / "reports"
            with patch("services.reporting.report_builder.REPORT_HISTORY", history), patch("services.reporting.report_builder.DEFAULT_REPORT_DIR", output), patch("monitoring.events.EVENT_LOG", Path(folder) / "events.jsonl"):
                result = generate_report(_trace(), output_dir=output)
                reports = list_reports()
            pdf = Path(result["pdf_path"])
            excel = Path(result["excel_path"])
            self.assertTrue(pdf.is_file() and pdf.stat().st_size > 100)
            self.assertTrue(excel.is_file() and excel.stat().st_size > 100)
            self.assertIn(b"%PDF", pdf.read_bytes()[:8])
            workbook = load_workbook(excel, read_only=True)
            self.assertIn("Business Data", workbook.sheetnames)
            self.assertIn("Chart", workbook.sheetnames)
            self.assertEqual(workbook["Business Data"].max_row, 3)
            workbook.close()
            self.assertEqual(len(reports), 1)
            record = json.loads(history.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(record["report_id"], result["report_id"])


if __name__ == "__main__":
    unittest.main()
