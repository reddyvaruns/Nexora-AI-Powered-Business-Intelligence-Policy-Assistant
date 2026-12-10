import streamlit as st

from security.streamlit_auth import require_employee

require_employee()

from monitoring.events import read_events
from monitoring.metrics import monitoring_summary

st.title("Monitoring")
st.caption("Local, privacy-minimized service telemetry. User prompts, SQL text, email addresses, and message bodies are not included.")

summary = monitoring_summary()
first = st.columns(4)
first[0].metric("Orchestrations", summary["event_types"].get("orchestration", 0))
first[1].metric("Tool calls", summary["tool_calls"])
first[2].metric("Tool failures", summary["tool_failures"])
first[3].metric("Average tool time", f"{summary['average_tool_duration_ms']} ms")
second = st.columns(4)
second[0].metric("SQL calls", summary["sql_calls"])
second[1].metric("SQL successes", summary["sql_successes"])
second[2].metric("RAG calls", summary["rag_calls"])
second[3].metric("Verified citations", summary["rag_citations"])
third = st.columns(3)
third[0].metric("Model calls", summary["model_calls"])
third[1].metric("Prompt tokens", summary["prompt_tokens"])
third[2].metric("Completion tokens", summary["completion_tokens"])
st.caption(summary["llm_cost_note"])

st.subheader("Recent events")
events = list(reversed(read_events(200)))
display_fields = ("timestamp", "event", "status", "intent", "server", "tool", "duration_ms", "row_count", "citation_count", "report_id", "operation", "table", "actor", "error_type")
if events:
    st.dataframe([{key: event.get(key) for key in display_fields if key in event} for event in events], width="stretch", hide_index=True)
else:
    st.info("No local telemetry has been recorded yet.")
