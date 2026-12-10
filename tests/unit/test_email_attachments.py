from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents.productivity_agent.email.approval_store import (
    _validated_attachments,
    draft_for_approval,
    send_approved_email,
    update_pending_email_draft,
)


class EmailAttachmentTests(unittest.TestCase):
    def test_only_generated_pdf_and_excel_files_under_report_directory_are_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "reports"
            root.mkdir()
            pdf = root / "report.pdf"
            pdf.write_bytes(b"%PDF-test")
            outside = Path(folder) / "private.txt"
            outside.write_text("not a report", encoding="utf-8")
            with patch("services.reporting.report_builder.DEFAULT_REPORT_DIR", root):
                metadata = _validated_attachments([str(pdf)])
                self.assertEqual(metadata[0]["filename"], "report.pdf")
                contents = _validated_attachments([str(pdf)], read_contents=True)
                self.assertEqual(contents[0]["data"], b"%PDF-test")
                with self.assertRaisesRegex(ValueError, "generated Nexora reports"):
                    _validated_attachments([str(outside)])

    def test_report_attachment_is_stored_in_pending_draft_without_sending(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "reports"
            root.mkdir()
            pdf = root / "report.pdf"
            pdf.write_bytes(b"%PDF-test")
            queue = Path(folder) / "email_drafts.json"
            with (
                patch("services.reporting.report_builder.DEFAULT_REPORT_DIR", root),
                patch("agents.productivity_agent.email.approval_store.QUEUE", queue),
                patch("agents.productivity_agent.email.approval_store.draft_email_content", return_value=SimpleNamespace(subject="Report", body="Please see the attached report.")),
                patch("monitoring.events.EVENT_LOG", Path(folder) / "events.jsonl"),
            ):
                draft = draft_for_approval(["person@example.com"], "Attach the report", attachments=[str(pdf)])
            self.assertEqual(draft["status"], "pending")
            self.assertEqual(draft["attachments"][0]["filename"], "report.pdf")
            self.assertTrue(queue.is_file())

    def test_approved_send_receives_validated_attachment_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "reports"
            root.mkdir()
            pdf = root / "report.pdf"
            pdf.write_bytes(b"%PDF-test")
            queue = Path(folder) / "email_drafts.json"
            audit = Path(folder) / "email_audit.jsonl"
            queue.write_text(
                '[{"id":"draft-1","to":["person@example.com"],"cc":[],"subject":"Report",'
                '"body":"See attached.","attachments":[{"path":"' + str(pdf).replace("\\", "\\\\") + '"}],'
                '"status":"approved"}]',
                encoding="utf-8",
            )
            with (
                patch("services.reporting.report_builder.DEFAULT_REPORT_DIR", root),
                patch("agents.productivity_agent.email.approval_store.QUEUE", queue),
                patch("agents.productivity_agent.email.approval_store.AUDIT", audit),
                patch("agents.productivity_agent.email.approval_store.send_email", return_value={"sent": False, "recipients": ["person@example.com"]}) as send,
                patch("monitoring.events.EVENT_LOG", Path(folder) / "events.jsonl"),
            ):
                result = send_approved_email("draft-1")
            self.assertEqual(result["status"], "dry_run")
            attachments = send.call_args.args[4]
            self.assertEqual(attachments[0]["data"], b"%PDF-test")
            self.assertEqual(attachments[0]["filename"], "report.pdf")

    def test_editing_keeps_draft_pending_and_approved_drafts_are_immutable(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = Path(folder) / "email_drafts.json"
            queue.write_text(
                '[{"id":"draft-1","to":["person@example.com"],"cc":[],"subject":"Old subject",'
                '"body":"Old body.","attachments":[],"status":"pending"}]',
                encoding="utf-8",
            )
            with (
                patch("agents.productivity_agent.email.approval_store.QUEUE", queue),
                patch.dict("os.environ", {"DEMO_USERNAME": "employee-1"}),
                patch("monitoring.events.EVENT_LOG", Path(folder) / "events.jsonl"),
            ):
                edited = update_pending_email_draft(
                    "draft-1", "employee-1", ["new@example.com"], "Updated subject", "Updated body."
                )
                self.assertEqual(edited["status"], "pending")
                self.assertEqual(edited["subject"], "Updated subject")
                queue.write_text(queue.read_text(encoding="utf-8").replace('"pending"', '"approved"'), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Only a pending"):
                    update_pending_email_draft(
                        "draft-1", "employee-1", ["new@example.com"], "Another subject", "Another body."
                    )


if __name__ == "__main__":
    unittest.main()
