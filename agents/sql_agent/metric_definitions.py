"""
metric_definitions.py - business metric glossary (e.g. "revenue", "churn rate").

Edit agents/sql_agent/metrics.json (or set METRICS_FILE). Format:
[
  {
    "name": "Revenue",
    "description": "Total value of completed orders",
    "synonyms": ["sales", "turnover"],
    "sql": "SUM(orders.total_amount) FILTER (WHERE orders.status = 'completed')",
    "notes": "optional extra rules, e.g. exclude refunds"
  }
]
A metric is used when the question mentions its name/synonym, or when it is
semantically close (Qdrant, after running index_metrics()).
"""
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from .schema_retrieval import index_documents, search_documents

load_dotenv()

METRICS_FILE = Path(os.getenv("METRICS_FILE", Path(__file__).parent / "metrics.json"))
METRICS_COLLECTION = os.getenv("METRICS_COLLECTION", "nexora_metrics")
METRICS_TOP_K = int(os.getenv("METRICS_TOP_K", 5))
METRICS_MIN_SCORE = float(os.getenv("METRICS_MIN_SCORE", 0.5))


def load_metrics() -> list[dict]:
    if not METRICS_FILE.exists():
        return []
    return json.loads(METRICS_FILE.read_text(encoding="utf-8"))


def index_metrics() -> int:
    docs = [
        {
            "key": m["name"],
            "name": m["name"],
            "text": " | ".join(
                filter(None, [m["name"], m.get("description"), ", ".join(m.get("synonyms", []))])
            ),
        }
        for m in load_metrics()
    ]
    return index_documents(METRICS_COLLECTION, docs)


def _mentioned(question: str, metric: dict) -> bool:
    q = question.lower()
    terms = [metric["name"], *metric.get("synonyms", [])]
    return any(re.search(rf"\b{re.escape(t.lower())}\b", q) for t in terms)


def _format(m: dict) -> str:
    line = f"- {m['name']}: {m.get('description', '')} | SQL: {m['sql']}"
    return line + (f" | Notes: {m['notes']}" if m.get("notes") else "")


def get_metric_context(question: str, k: int = METRICS_TOP_K) -> str:
    metrics = load_metrics()
    if not metrics:
        return ""
    by_name = {m["name"]: m for m in metrics}
    chosen = [m for m in metrics if _mentioned(question, m)]  # exact mentions first
    try:
        for h in search_documents(METRICS_COLLECTION, question, k, METRICS_MIN_SCORE):
            m = by_name.get(h["name"])
            if m and m not in chosen:
                chosen.append(m)
    except Exception:
        pass  # keyword matches are still used
    return "\n".join(_format(m) for m in chosen[:k])
