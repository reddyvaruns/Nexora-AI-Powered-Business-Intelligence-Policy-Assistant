"""Single conversational interface for policy, BI, reports, and email approval."""
from pathlib import Path
import json
import os

import streamlit as st

from security.streamlit_auth import require_employee

employee_profile = require_employee()
employee = employee_profile["username"]

from agents.orchestrator.graph import run_query
from agents.orchestrator.mcp_client import call_mcp_tool_sync
from agents.productivity_agent.email.approval_store import (
    approve_email_draft,
    list_email_drafts,
    reject_email_draft,
    update_pending_email_draft,
)
from agents.rag_agent.ingestion_pipeline import ingest_pdf
from agents.sql_agent.database_changes import (
    approve_database_change,
    list_database_changes,
    list_pending_changes,
)
from agents.sql_agent.database_operations import ALLOWED_TABLES
from services.reporting.report_builder import DEFAULT_REPORT_DIR, list_reports

st.title("Nexora")
st.caption("Ask about company policies or business data, request a report, or draft an email with a report attached.")

if "nexora_messages" not in st.session_state:
    legacy_messages = st.session_state.get("assistant_messages") or st.session_state.get("messages") or []
    st.session_state.nexora_messages = list(legacy_messages)
if "nexora_conversation_id" not in st.session_state:
    st.session_state.nexora_conversation_id = st.session_state.get("assistant_conversation_id")


def _download_report(report_result: dict, key: str) -> None:
    root = DEFAULT_REPORT_DIR.resolve()
    paths = []
    for name in ("pdf_path", "excel_path"):
        try:
            path = Path(report_result.get(name, "")).resolve()
            path.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            st.error("The report path is outside the Nexora report directory.")
            return
        if not path.is_file():
            st.warning("The report files are no longer available on this machine.")
            return
        paths.append(path)
    pdf_path, excel_path = paths
    preview = report_result.get("preview", {})
    st.markdown(f"**{preview.get('title', report_result.get('title', 'Business report'))}**")
    if preview:
        with st.expander("Report preview"):
            st.markdown("**Executive summary**")
            st.write(preview.get("executive_summary", ""))
            if preview.get("key_findings"):
                st.markdown("**Verified findings**")
                st.markdown(preview["key_findings"])
            if preview.get("recommendations"):
                st.markdown("**Recommendation**")
                st.write(preview["recommendations"])
            st.caption(preview.get("methodology", ""))
    if preview.get("numeric_claims_verified") is False:
        st.warning("Some numeric findings were excluded because they did not match the validated SQL evidence.")
        for warning in preview.get("warnings", []):
            st.caption(warning)
    left, right = st.columns(2)
    left.download_button(
        "Download PDF report",
        pdf_path.read_bytes(),
        file_name=pdf_path.name,
        mime="application/pdf",
        key=f"{key}_pdf",
        width="stretch",
    )
    right.download_button(
        "Download Excel data",
        excel_path.read_bytes(),
        file_name=excel_path.name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"{key}_xlsx",
        width="stretch",
    )


def _render_email_draft(draft_result: dict, current_drafts: dict[str, dict]) -> None:
    draft_id = draft_result.get("approval_id")
    if not draft_id:
        return
    draft = current_drafts.get(draft_id)
    if not draft:
        st.warning("The email draft was not found in the local approval queue.")
        return
    st.markdown("#### Email draft · review before sending")
    st.write("**To:**", ", ".join(draft.get("to", [])))
    if draft.get("cc"):
        st.write("**Cc:**", ", ".join(draft["cc"]))
    st.write("**Subject:**", draft.get("subject", ""))
    st.text(draft.get("body", ""))
    attachments = draft.get("attachments", [])
    if attachments:
        st.write("**Attached report files:**", ", ".join(item.get("filename", "Report") for item in attachments))
    for error in draft.get("errors", []):
        st.error(error)
    for warning in draft.get("warnings", []):
        st.warning(warning)

    status = draft.get("status", "unknown")
    st.caption(f"Draft status: {status.replace('_', ' ').title()} · Approval ID: {draft_id}")
    if status == "pending":
        with st.form(f"edit_email_draft_{draft_id}"):
            edited_to = st.text_input("To", value=", ".join(draft.get("to", [])), key=f"edit_to_{draft_id}")
            edited_cc = st.text_input("Cc", value=", ".join(draft.get("cc", [])), key=f"edit_cc_{draft_id}")
            edited_subject = st.text_input("Subject", value=draft.get("subject", ""), key=f"edit_subject_{draft_id}")
            edited_body = st.text_area("Email body", value=draft.get("body", ""), height=180, key=f"edit_body_{draft_id}")
            save_edits = st.form_submit_button("Save edits (approval still required)")
        if save_edits:
            try:
                update_pending_email_draft(
                    draft_id,
                    employee,
                    [address.strip() for address in edited_to.split(",")],
                    edited_subject,
                    edited_body,
                    [address.strip() for address in edited_cc.split(",") if address.strip()],
                )
                st.session_state.pop(f"review_{draft_id}", None)
                st.success("Edits saved. Review the updated draft and approve it before sending.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        reviewed = st.checkbox("I reviewed this exact draft and its attachments", key=f"review_{draft_id}")
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve draft", key=f"approve_{draft_id}", disabled=not reviewed or bool(draft.get("errors")), type="primary"):
            approve_email_draft(draft_id, employee, confirmed=True)
            st.rerun()
        if reject_col.button("Reject draft", key=f"reject_{draft_id}"):
            reject_email_draft(draft_id, employee, confirmed=True)
            st.rerun()
    elif status == "approved":
        st.success("Approved. Sending still requires a separate confirmation below.")
        send_confirmed = st.checkbox("Send this approved email now", key=f"send_review_{draft_id}")
        if st.button("Send approved email", key=f"send_{draft_id}", disabled=not send_confirmed, type="primary"):
            with st.spinner("Sending the approved email..."):
                sent = run_query(f"send email approval {draft_id}")
            if sent.get("execution_status") == "completed":
                st.success(sent.get("final_response", "Email delivery completed."))
            else:
                st.error(sent.get("final_response", "The email could not be sent. Check the local service logs."))
            st.rerun()
    elif status == "sent":
        st.success("Email sent.")
    elif status == "dry_run":
        st.info("Dry run completed; no email was sent.")
    elif status == "rejected":
        st.info("This draft was rejected. Nothing was sent.")
    elif status == "failed":
        st.error("Sending failed. The email was not confirmed as delivered; check the local service logs before retrying.")


with st.sidebar:
    st.caption("Business data queries are read-only. Email drafts and risky data changes require explicit human review.")
    if st.button("Clear conversation", width="stretch"):
        st.session_state.nexora_messages = []
        st.session_state.nexora_conversation_id = None
        st.rerun()

    with st.expander("Request a database change"):
        st.caption("This creates a reviewable SQL proposal only. Approval and execution are separate actions.")
        with st.form("database_change_request"):
            operation = st.selectbox("Operation", ["update", "delete", "insert"])
            table_name = st.selectbox("Table", sorted(ALLOWED_TABLES))
            values_text = st.text_area("Values as JSON", value="{}", help="For DELETE, keep this as {}.")
            key_text = st.text_area("Primary key values as JSON", value="{}", help="UPDATE and DELETE require every logical key field.")
            propose = st.form_submit_button("Generate SQL proposal", type="primary")
        if propose:
            try:
                values = json.loads(values_text)
                key = json.loads(key_text)
                if not isinstance(values, dict) or not isinstance(key, dict):
                    raise ValueError("Values and key must each be a JSON object.")
                proposal = call_mcp_tool_sync("sql", "propose_risky_query", {
                    "operation": operation,
                    "table_name": table_name,
                    "values": values,
                    "key": key,
                })
                st.success(f"SQL proposal created: {proposal.get('proposal_id', 'unavailable')}")
                st.rerun()
            except (ValueError, json.JSONDecodeError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Proposal could not be created ({type(exc).__name__}). Check the local service logs.")

    st.divider()
    st.subheader("Add company policy PDFs")
    uploads = st.file_uploader("PDF files (25 MB max each)", type="pdf", accept_multiple_files=True, key="nexora_policy_upload")
    done = st.session_state.setdefault("nexora_ingested", set())
    for uploaded in uploads or []:
        upload_key = f"{uploaded.name}:{uploaded.size}"
        if upload_key in done:
            continue
        try:
            with st.spinner(f"Indexing {uploaded.name}..."):
                result = ingest_pdf(uploaded.getvalue(), uploaded.name)
            st.success(f"{result['source']}: {result['status']} ({result['chunks']} chunks)")
            done.add(upload_key)
        except Exception as exc:
            st.error(f"{uploaded.name}: ingestion failed ({type(exc).__name__}). Check the local service logs.")

    st.divider()
    st.subheader("Recent reports")
    for report in list_reports(limit=5):
        with st.expander(report.get("title", "Business report")):
            st.caption(report.get("question", ""))
            _download_report(report, f"history_{report['report_id']}")

messages = st.session_state.nexora_messages
email_drafts = {draft["id"]: draft for draft in list_email_drafts() if draft.get("id")}

for index, message in enumerate(messages):
    with st.chat_message(message["role"]):
        st.markdown(message.get("content", ""))
        if message.get("role") != "assistant":
            continue
        trace = message.get("trace", {})
        if not isinstance(trace, dict):
            sources = message.get("sources", [])
            if sources:
                with st.expander(f"Sources ({len(sources)})"):
                    for citation in sources:
                        st.markdown(f"- **{citation.get('source', 'Document')}**, page {citation.get('page', '?')}")
            continue
        results = trace.get("tool_results", {})
        sql_result = results.get("sql") if isinstance(results, dict) else None
        if isinstance(sql_result, dict) and sql_result.get("success"):
            if sql_result.get("rows"):
                st.dataframe(sql_result["rows"], width="stretch", hide_index=True)
            if sql_result.get("sql"):
                with st.expander("Validated SQL and execution details"):
                    st.code(sql_result["sql"], language="sql")
                    st.caption(f"{sql_result.get('row_count', 0)} rows · {sql_result.get('attempts', 0)} attempt(s) · {sql_result.get('elapsed_ms', 'n/a')} ms")
        report_result = results.get("report") if isinstance(results, dict) else None
        if isinstance(report_result, dict):
            _download_report(report_result, f"message_{index}_{report_result.get('report_id', 'report')}")
        elif isinstance(results, dict) and results.get("report_error"):
            st.warning(f"The findings are available, but the downloadable report could not be created ({results['report_error']}).")
        citations = trace.get("citations", [])
        if citations:
            with st.expander(f"Sources ({len(citations)})"):
                for citation in citations:
                    st.markdown(f"- **{citation.get('source', 'Document')}**, page {citation.get('page', '?')}")
        email_result = results.get("email") if isinstance(results, dict) else None
        if isinstance(email_result, dict):
            _render_email_draft(email_result, email_drafts)

linked_drafts = set()
for message in messages:
    trace = message.get("trace")
    results = trace.get("tool_results") if isinstance(trace, dict) else None
    email_result = results.get("email") if isinstance(results, dict) else None
    if isinstance(email_result, dict) and email_result.get("approval_id"):
        linked_drafts.add(email_result["approval_id"])
unlinked_drafts = [
    draft for draft in email_drafts.values()
    if draft.get("status") in {"pending", "approved"} and draft.get("id") not in linked_drafts
]
if unlinked_drafts:
    st.divider()
    st.subheader("Email drafts awaiting review")
    st.caption("These drafts were created by an earlier request and are still available for review here.")
    for draft in unlinked_drafts:
        with st.container(border=True):
            _render_email_draft({"approval_id": draft["id"]}, email_drafts)

pending_changes = list_pending_changes()
approved_changes = list_database_changes("approved")
if pending_changes or approved_changes:
    st.divider()
    st.subheader("Data change proposals")
    for proposal in pending_changes:
        with st.container(border=True):
            st.markdown(f"**Pending review:** {proposal['operation'].upper()} `{proposal['table']}`")
            st.code(proposal["sql_preview"], language="sql")
            st.markdown("Before state")
            st.json(proposal["before"])
            st.markdown("Proposed values")
            st.json(proposal["values"])
            reviewed = st.checkbox("I reviewed this exact SQL and row preview", key=f"change_review_{proposal['id']}")
            if st.button("Approve SQL proposal", key=f"change_approve_{proposal['id']}", disabled=not reviewed, type="primary"):
                approve_database_change(proposal["id"], employee, confirmed=True)
                st.rerun()

    for proposal in approved_changes:
        with st.container(border=True):
            st.markdown(f"**Approved, not yet executed:** {proposal['operation'].upper()} `{proposal['table']}`")
            st.code(proposal["sql_preview"], language="sql")
            execute_confirmed = st.checkbox("Execute this approved SQL now", key=f"change_execute_review_{proposal['id']}")
            configured_writer = bool(os.getenv("DATABASE_WRITE_URL"))
            if not configured_writer:
                st.info("DATABASE_WRITE_URL is not configured, so execution is disabled.")
            if st.button("Execute approved change", key=f"change_execute_{proposal['id']}", disabled=not (execute_confirmed and configured_writer)):
                try:
                    outcome = call_mcp_tool_sync("sql", "execute_approved_query", {"proposal_id": proposal["id"]})
                    if not isinstance(outcome, dict) or outcome.get("status") != "executed":
                        raise RuntimeError("Database execution was not confirmed.")
                    st.success("Approved change executed.")
                except Exception as exc:
                    st.error(f"The approved change was not confirmed as executed ({type(exc).__name__}). Check the local service logs and database audit file.")
                st.rerun()

if question := st.chat_input("Ask about policies or business data, or request a report or email draft..."):
    messages.append({"role": "user", "content": question})
    history = [
        {"role": item["role"], "content": item["content"]}
        for item in messages[:-1]
        if item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str)
    ]
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        try:
            with st.status("Working on your request...", expanded=False) as status:
                result = run_query(question, st.session_state.nexora_conversation_id, history=history)
                st.session_state.nexora_conversation_id = result.get("conversation_id")
                execution = result.get("execution_status")
                if execution == "completed":
                    status.update(label="Request completed", state="complete")
                elif execution in {"awaiting_approval", "awaiting_input", "partial"}:
                    status.update(label="Review or follow-up needed", state="complete")
                else:
                    status.update(label="Request could not be completed", state="error")
        except Exception as exc:
            result = {
                "query": question,
                "execution_status": "failed",
                "error": type(exc).__name__,
                "final_response": "The assistant could not complete this request. Check the local service logs and try again.",
                "tool_results": {},
            }
        response = result.get("final_response", "No response was returned.")
        st.markdown(response)
        results = result.get("tool_results", {})
        sql_result = results.get("sql") if isinstance(results, dict) else None
        if isinstance(sql_result, dict) and sql_result.get("success"):
            if sql_result.get("rows"):
                st.dataframe(sql_result["rows"], width="stretch", hide_index=True)
            if sql_result.get("sql"):
                with st.expander("Validated SQL and execution details"):
                    st.code(sql_result["sql"], language="sql")
                    st.caption(f"{sql_result.get('row_count', 0)} rows · {sql_result.get('attempts', 0)} attempt(s) · {sql_result.get('elapsed_ms', 'n/a')} ms")
        report_result = results.get("report") if isinstance(results, dict) else None
        if isinstance(report_result, dict):
            _download_report(report_result, f"new_{report_result.get('report_id', 'report')}")
        elif isinstance(results, dict) and results.get("report_error"):
            st.warning(f"The findings are available, but the downloadable report could not be created ({results['report_error']}).")
        citations = result.get("citations", [])
        if citations:
            with st.expander(f"Sources ({len(citations)})"):
                for citation in citations:
                    st.markdown(f"- **{citation.get('source', 'Document')}**, page {citation.get('page', '?')}")
        email_result = results.get("email") if isinstance(results, dict) else None
        if isinstance(email_result, dict):
            current_drafts = {draft["id"]: draft for draft in list_email_drafts() if draft.get("id")}
            _render_email_draft(email_result, current_drafts)
    messages.append({"role": "assistant", "content": response, "trace": result})
