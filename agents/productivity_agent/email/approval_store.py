"""Local approval gate for MCP email drafts. SMTP is reachable only after UI approval."""
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .email_drafter import draft_email_content
from .email_sender import send_email
from .email_validator import check_draft
from monitoring.events import record_event

QUEUE = Path("outputs/approval_requests/email_drafts.json")
AUDIT = Path("outputs/email_audit.jsonl")
MAX_ATTACHMENT_BYTES = 12 * 1024 * 1024
MAX_TOTAL_ATTACHMENT_BYTES = 20 * 1024 * 1024


def _validated_attachments(paths: list[str] | None, *, read_contents: bool = False) -> list[dict]:
    from services.reporting.report_builder import DEFAULT_REPORT_DIR

    allowed = {
        ".pdf": ("application", "pdf"),
        ".xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }
    root = DEFAULT_REPORT_DIR.resolve()
    result = []
    total = 0
    for raw_path in paths or []:
        path = Path(raw_path).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError("Email attachments must be generated Nexora reports.") from exc
        media = allowed.get(path.suffix.lower())
        if not media or not path.is_file():
            raise ValueError("Only existing Nexora PDF and Excel reports may be attached.")
        size = path.stat().st_size
        total += size
        if size > MAX_ATTACHMENT_BYTES or total > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError("The report attachments exceed the email size limit.")
        item = {"path": str(path), "filename": path.name, "size_bytes": size}
        if read_contents:
            item.update({"data": path.read_bytes(), "maintype": media[0], "subtype": media[1]})
        result.append(item)
    return result


def _load() -> list[dict]:
    return json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else []


def _save(items: list[dict]) -> None:
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    temporary = QUEUE.with_suffix(".tmp")
    temporary.write_text(json.dumps(items, indent=2), encoding="utf-8")
    temporary.replace(QUEUE)


def draft_for_approval(
    to: list[str], instructions: str, cc: list[str] | None = None, tone: str = "professional", history: list[dict] | None = None, attachments: list[str] | None = None
) -> dict:
    recipients = [addr.strip() for addr in to if addr.strip()]
    copies = [addr.strip() for addr in (cc or []) if addr.strip()]
    safe_attachments = _validated_attachments(attachments)
    draft = draft_email_content(instructions, recipients, tone, history=history)
    errors, warnings = check_draft(recipients, copies, draft.subject, draft.body)
    item = {
        "id": uuid.uuid4().hex,
        "to": recipients,
        "cc": copies,
        "subject": draft.subject,
        "body": draft.body,
        "attachments": safe_attachments,
        "errors": errors,
        "warnings": warnings,
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    queue = _load()
    queue.append(item)
    _save(queue)
    record_event("email_draft_created", draft_id=item["id"], status="pending", recipient_count=len(recipients))
    return item


def validate_email_draft(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict:
    errors, warnings = check_draft(to, cc or [], subject, body)
    return {"valid": not errors, "errors": errors, "warnings": warnings}


def update_pending_email_draft(
    draft_id: str,
    updated_by: str,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
) -> dict:
    """Edit a pending draft. Saving edits never approves or sends the email."""
    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    if not configured_employee or not updated_by or updated_by != configured_employee:
        raise ValueError("Draft edits must be recorded for the configured employee.")
    if not isinstance(to, list) or not isinstance(cc or [], list):
        raise ValueError("Recipients must be lists of email addresses.")
    recipients = [addr.strip() for addr in to if isinstance(addr, str) and addr.strip()]
    copies = [addr.strip() for addr in (cc or []) if isinstance(addr, str) and addr.strip()]
    if len(recipients) != len(to) or len(copies) != len(cc or []):
        raise ValueError("Recipient addresses must be non-empty strings.")
    errors, warnings = check_draft(recipients, copies, subject, body)
    if errors:
        raise ValueError("Draft validation failed: " + "; ".join(errors))
    queue = _load()
    item = next((draft for draft in queue if draft["id"] == draft_id), None)
    if not item or item["status"] != "pending":
        raise ValueError("Only a pending email draft can be edited.")
    item.update({
        "to": recipients,
        "cc": copies,
        "subject": subject.strip(),
        "body": body.strip(),
        "warnings": warnings,
        "updated_by": updated_by,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
    })
    _save(queue)
    record_event("email_draft_edited", draft_id=draft_id, actor=updated_by, status="pending")
    return item


def list_email_drafts(status: str | None = None) -> list[dict]:
    items = _load()
    return [item for item in items if status is None or item["status"] == status]


def approve_email_draft(draft_id: str, approved_by: str, confirmed: bool = False) -> dict:
    if not confirmed:
        raise ValueError("Explicit review and confirmation are required.")
    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    if not configured_employee or not approved_by or approved_by != configured_employee:
        raise ValueError("Approval must be recorded for the configured employee.")
    queue = _load()
    item = next((draft for draft in queue if draft["id"] == draft_id), None)
    if not item or item["status"] != "pending":
        raise ValueError("Only a pending email draft can be approved.")
    errors, warnings = check_draft(item["to"], item["cc"], item["subject"], item["body"])
    if errors:
        raise ValueError("Draft validation failed: " + "; ".join(errors))
    item["warnings"] = warnings
    item["status"] = "approved"
    item["approved_by"] = approved_by
    item["approved_at"] = datetime.now(timezone.utc).isoformat()
    _save(queue)
    record_event("email_draft_approved", draft_id=draft_id, actor=approved_by)
    return item


def reject_email_draft(draft_id: str, rejected_by: str, confirmed: bool = False) -> dict:
    if not confirmed:
        raise ValueError("Explicit review and confirmation are required.")
    configured_employee = os.getenv("DEMO_USERNAME", "").strip()
    if not configured_employee or not rejected_by or rejected_by != configured_employee:
        raise ValueError("Rejection must be recorded for the configured employee.")
    queue = _load()
    item = next((draft for draft in queue if draft["id"] == draft_id), None)
    if not item or item["status"] != "pending":
        raise ValueError("Only a pending email draft can be rejected.")
    item["status"] = "rejected"
    item["rejected_by"] = rejected_by
    item["rejected_at"] = datetime.now(timezone.utc).isoformat()
    _save(queue)
    record_event("email_draft_rejected", draft_id=draft_id, actor=rejected_by)
    return item


def send_approved_email(draft_id: str) -> dict:
    queue = _load()
    item = next((draft for draft in queue if draft["id"] == draft_id), None)
    if not item:
        raise ValueError("Email draft was not found.")
    if item["status"] != "approved":
        raise ValueError("The draft has not been approved by the user in the Nexora chat.")
    errors, warnings = check_draft(item["to"], item["cc"], item["subject"], item["body"])
    if errors:
        raise ValueError("Draft validation failed: " + "; ".join(errors))
    item["warnings"] = warnings
    item["status"] = "sending"
    _save(queue)

    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    try:
        paths = [attachment.get("path", "") for attachment in item.get("attachments", [])]
        attachments = _validated_attachments(paths, read_contents=True)
        result = send_email(item["to"], item["subject"], item["body"], item["cc"], attachments)
    except Exception as exc:
        item["status"] = "failed"
        item["error"] = str(exc)[:300]
        _save(queue)
        record_event("email_send", draft_id=draft_id, status="failed", error_type=type(exc).__name__)
        with AUDIT.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"id": draft_id, "status": "failed", "at": datetime.now(timezone.utc).isoformat()}) + "\n")
        raise

    item["status"] = "sent" if result.get("sent") else "dry_run"
    item["send_result"] = result
    item["sent_at"] = datetime.now(timezone.utc).isoformat()
    _save(queue)
    record_event("email_send", draft_id=draft_id, status=item["status"], recipient_count=len(result.get("recipients", [])))
    with AUDIT.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"id": draft_id, "status": item["status"], "at": item["sent_at"]}) + "\n")
    return {"id": draft_id, "status": item["status"], "recipients": result.get("recipients", [])}
