"""Append-only local event log; records metadata only, never prompts or secrets."""
from datetime import datetime, timezone
import json
from pathlib import Path
import threading

ROOT = Path(__file__).resolve().parents[1]
EVENT_LOG = ROOT / "outputs" / "nexora_events.jsonl"
_LOCK = threading.Lock()
ALLOWED_DETAIL_KEYS = {
    "conversation_id", "intent", "status", "duration_ms", "error_type", "server", "tool", "success",
    "row_count", "sql_elapsed_ms", "citation_count", "result_rows", "result_count", "provider", "model",
    "prompt_tokens", "completion_tokens", "total_tokens", "cost_usd", "report_id", "numeric_claims_verified",
    "citations", "sql_rows", "proposal_id", "operation", "table", "actor", "affected_rows", "recipient_count",
    "draft_id", "channel", "blocked", "answer_verified", "attempt_count", "error_location",
}


def record_event(event: str, **details) -> None:
    safe = {}
    for key, value in details.items():
        if key in ALLOWED_DETAIL_KEYS and (value is None or isinstance(value, (str, int, float, bool))):
            safe[key] = value[:200] if isinstance(value, str) else value
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), "event": event, **safe}
    try:
        with _LOCK:
            EVENT_LOG.parent.mkdir(parents=True, exist_ok=True)
            with EVENT_LOG.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # Telemetry must never interrupt a protected business workflow.
        return


def read_events(limit: int = 5000) -> list[dict]:
    if limit < 1 or limit > 50000:
        raise ValueError("limit must be between 1 and 50,000")
    if not EVENT_LOG.exists():
        return []
    lines = EVENT_LOG.read_text(encoding="utf-8").splitlines()[-limit:]
    events = []
    for line in lines:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events
