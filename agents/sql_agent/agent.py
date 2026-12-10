"""
agent.py - SQL sub-agent orchestrator.

question -> schema + metric retrieval -> SQL generation -> validation
         -> read-only execution (retry with error feedback)
         -> analysis -> insights -> chart

Usage:
  python -m agents.sql_agent.agent --index
  python -m agents.sql_agent.agent "Top 5 products by revenue"
(run from the project root)
"""
import json
import os
import sys

from dotenv import load_dotenv

from .insight_generator import generate_insights
from .metric_definitions import get_metric_context, index_metrics
from .query_executor import QueryExecutionError, execute_query, to_records
from .result_analyzer import analyze
from .schema_retrieval import get_schema_context, index_schema
from .sql_generator import generate_sql
from .sql_validator import validate_sql
from .visualization import create_chart
from security.guardrails import inspect_user_input
from security.data_change import is_database_change_request
from security.conversation import normalize_history
from monitoring.events import record_event
import time

load_dotenv()

MAX_RETRIES = int(os.getenv("SQL_MAX_RETRIES", 2))
ROWS_RETURNED = 100  # rows included in the response payload


def _fail(question: str, error: str, attempts: int = 0, sql: str | None = None) -> dict:
    return {
        "success": False, "question": question, "sql": sql, "attempts": attempts,
        "row_count": 0, "truncated": False, "columns": [], "rows": [],
        "analysis": None, "insights": None, "chart_path": None, "error": error,
    }


def _run_sql_agent(question: str, with_insights: bool = True, with_chart: bool = True, history: list[dict] | None = None) -> dict:
    """
    Answer a business question from the database. JSON-serializable result:
    success, question, sql, attempts, row_count, truncated, columns, rows (<=100),
    analysis, insights, chart_path, error
    """
    question = (question or "").strip()
    if not question:
        return _fail(question, "Empty question.")
    if is_database_change_request(question):
        return _fail(
            question,
            "I can't delete, update, or otherwise change database records from a business analysis request. "
            "This BI tool only provides read-only insights. Submit a structured change request for human review "
            "using the structured data-change request in the Nexora chat if a change is needed.",
        )
    accepted, rejection = inspect_user_input(question)
    if not accepted:
        return _fail(question, rejection or "The request was rejected by input guardrails.")

    history = normalize_history(history)
    try:
        schema_question = question
        if history:
            schema_question = "Recent conversation:\n" + "\n".join(f"{item['role']}: {item['content']}" for item in history[-6:]) + f"\n\nCurrent question: {question}"
        schema = get_schema_context(schema_question)
        metrics = get_metric_context(schema_question)
    except Exception as e:
        return _fail(question, f"Schema retrieval failed ({type(e).__name__}). Check database and Qdrant connectivity.")

    last_sql, error, result, sql = None, None, None, None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            candidate = generate_sql(question, schema, metrics, last_sql, error, history=history)
        except Exception as e:
            return _fail(question, f"SQL generation failed ({type(e).__name__}). Check the configured model service.", attempt, last_sql)
        if candidate is None:
            return _fail(question, "The available tables don't contain the data needed to answer this.", attempt)

        check = validate_sql(candidate)
        if not check.ok:
            last_sql, error = candidate, f"Validation failed: {check.error}"
            continue
        try:
            result = execute_query(check.sql)
        except QueryExecutionError as e:
            last_sql, error = check.sql, str(e)
            continue
        sql = check.sql
        break
    else:
        return _fail(question, "Could not produce a working read-only query after the configured retries. Review the generated SQL and local service logs.", attempt, last_sql)

    df = result.df
    profile = analyze(df)
    out = {
        "success": True, "question": question, "sql": sql, "attempts": attempt,
        "row_count": result.row_count, "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
        "columns": [str(c) for c in df.columns], "rows": to_records(df, ROWS_RETURNED),
        "analysis": profile, "insights": None, "chart_path": None, "error": None,
    }
    if with_insights:
        try:
            out["insights"] = generate_insights(question, sql, df, profile, result.truncated)
        except Exception as e:  # the data is still valid without insights
            out["insights"] = f"(Insights unavailable: {type(e).__name__})"
    if with_chart:
        try:
            out["chart_path"] = create_chart(df, title=question)
        except Exception:
            pass
    return out


def run_sql_agent(question: str, with_insights: bool = True, with_chart: bool = True, history: list[dict] | None = None) -> dict:
    started = time.perf_counter()
    result = _run_sql_agent(question, with_insights, with_chart, history)
    record_event("sql_analysis", success=bool(result.get("success")), duration_ms=round((time.perf_counter() - started) * 1000), row_count=result.get("row_count", 0), attempt_count=result.get("attempts", 0))
    return result


def index_all() -> dict:
    """Index table descriptions and metric definitions into Qdrant."""
    return {"tables_indexed": index_schema(), "metrics_indexed": index_metrics()}


if __name__ == "__main__":
    if "--index" in sys.argv:
        print(index_all())
    else:
        q = " ".join(sys.argv[1:]) or input("Question: ")
        print(json.dumps(run_sql_agent(q), indent=2, default=str))

