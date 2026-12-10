"""
email_validator.py - static checks + HUMAN-IN-THE-LOOP approval.

The graph can only reach the send step through approval_node, which pauses the
workflow (LangGraph interrupt) and shows the drafted email to the user.
Anything other than an explicit "approve" / "edit" never sends.
"""
import os
import re

from langgraph.graph import END
from langgraph.types import interrupt

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")  # used with fullmatch
PLACEHOLDER_RE = re.compile(r"\[[^\]\n]{2,60}\]")


def _max_revisions() -> int:
    return int(os.getenv("EMAIL_MAX_REVISIONS", 3))


def _as_list(value) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[;,]", value)
    return [str(v).strip() for v in value if str(v).strip()]


def format_preview(state: dict) -> str:
    cc = f"Cc: {', '.join(state['cc'])}\n" if state.get("cc") else ""
    return f"To: {', '.join(state['to'])}\n{cc}Subject: {state['subject']}\n\n{state['body']}"


def check_draft(to: list[str], cc: list[str], subject: str, body: str) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). Errors block sending; warnings are shown to the reviewer."""
    errors, warnings = [], []
    allowed = [d.strip().lower() for d in os.getenv("EMAIL_ALLOWED_DOMAINS", "").split(",") if d.strip()]
    recipients = to + cc

    if not to:
        errors.append("At least one recipient is required.")
    if len(recipients) > int(os.getenv("EMAIL_MAX_RECIPIENTS", 10)):
        errors.append(f"Too many recipients (max {os.getenv('EMAIL_MAX_RECIPIENTS', 10)}).")
    for addr in recipients:
        if not EMAIL_RE.fullmatch(addr):
            errors.append(f"Invalid email address: {addr!r}")
        elif allowed and addr.rsplit("@", 1)[1].lower() not in allowed:
            errors.append(f"Recipient domain not allowed: {addr}")
    if len({a.lower() for a in recipients}) != len(recipients):
        warnings.append("Duplicate recipients.")

    if not subject.strip():
        errors.append("Subject is empty.")
    elif "\n" in subject or "\r" in subject:
        errors.append("Subject must be a single line.")
    elif len(subject) > 200:
        errors.append("Subject is too long (max 200 characters).")
    if not body.strip():
        errors.append("Body is empty.")
    if PLACEHOLDER_RE.search(subject) or PLACEHOLDER_RE.search(body):
        warnings.append("The draft still contains [placeholders]. Choose 'edit' to fill them in before sending.")
    return errors, warnings


def validate_node(state: dict) -> dict:
    to = _as_list(state.get("to", []))
    cc = _as_list(state.get("cc", []))
    errors, warnings = check_draft(to, cc, state.get("subject", ""), state.get("body", ""))
    update = {"to": to, "cc": cc, "errors": errors, "warnings": warnings}
    if errors:
        update["status"] = "invalid"
        update["result"] = "The email was NOT sent because validation failed: " + "; ".join(errors)
    return update


def approval_node(state: dict) -> dict:
    """Pause and show the draft. Resume value: {"action": approve|edit|revise|reject, ...}."""
    revisions = state.get("revisions", 0)
    options = ["approve", "edit", "reject"]
    if revisions < _max_revisions():
        options.insert(2, "revise")

    decision = interrupt(
        {
            "type": "email_approval",
            "message": "Review the drafted email before it is sent.",
            "draft": {
                "to": state["to"],
                "cc": state.get("cc", []),
                "subject": state["subject"],
                "body": state["body"],
            },
            "preview": format_preview(state),
            "warnings": state.get("warnings", []),
            "revision": revisions,
            "options": options,
        }
    )

    if isinstance(decision, str):
        decision = {"action": decision}
    decision = decision or {}
    action = str(decision.get("action", "")).strip().lower()

    if action == "approve":
        return {"approved": True}

    if action == "edit":  # user's own changes; re-validated before sending
        edits = {}
        for key in ("to", "cc"):
            if decision.get(key) is not None:
                edits[key] = _as_list(decision[key])
        for key in ("subject", "body"):
            if decision.get(key) is not None:
                edits[key] = str(decision[key]).strip()
        return {"approved": True, **edits}

    if action == "revise" and "revise" in options:
        feedback = str(decision.get("feedback", "")).strip()
        if feedback:
            return {"approved": False, "feedback": feedback, "revisions": revisions + 1}

    # reject, unknown action, or invalid revise -> fail safe: never send
    reason = "The user rejected the email." if action == "reject" else "No valid approval was received."
    return {"approved": False, "status": "rejected", "result": f"{reason} Nothing was sent."}


def after_validate(state: dict) -> str:
    if state.get("errors"):
        return END
    return "send" if state.get("approved") else "approval"


def after_approval(state: dict) -> str:
    if state.get("status") == "rejected":
        return END
    return "validate" if state.get("approved") else "draft"
