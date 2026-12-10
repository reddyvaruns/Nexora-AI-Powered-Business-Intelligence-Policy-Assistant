"""Summary calculations for local tool, model, retrieval, SQL and report telemetry."""
from collections import Counter
import os

from monitoring.events import read_events


def record_model_usage(provider: str, model: str, prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
    prompt = max(0, int(prompt_tokens or 0))
    completion = max(0, int(completion_tokens or 0))
    event = {"provider": provider, "model": model, "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}
    try:
        input_rate = float(os.getenv("GROQ_INPUT_COST_PER_MILLION", ""))
        output_rate = float(os.getenv("GROQ_OUTPUT_COST_PER_MILLION", ""))
        if input_rate >= 0 and output_rate >= 0:
            event["cost_usd"] = round((prompt * input_rate + completion * output_rate) / 1_000_000, 8)
    except ValueError:
        pass
    record = {"type": "model_usage", **event}
    from monitoring.events import record_event
    record_event("model_usage", **{key: value for key, value in record.items() if key != "type"})


def monitoring_summary() -> dict:
    events = read_events()
    counts = Counter(item.get("event", "unknown") for item in events)
    models = [item for item in events if item.get("event") == "model_usage"]
    estimates = [float(item["cost_usd"]) for item in models if isinstance(item.get("cost_usd"), (int, float))]
    tools = [item for item in events if item.get("event") == "tool_execution"]
    sql_agent = [item for item in events if item.get("event") == "sql_analysis"]
    sql_direct = [item for item in tools if item.get("server") == "sql" and item.get("tool") == "execute_read_query"]
    sql = sql_agent + sql_direct
    rag_answers = [item for item in events if item.get("event") == "rag_answer"]
    rag_other = [item for item in tools if item.get("server") == "rag" and item.get("tool") != "get_citations"]
    rag = rag_answers + rag_other
    durations = [int(item["duration_ms"]) for item in tools if isinstance(item.get("duration_ms"), (int, float))]
    return {
        "event_count": len(events),
        "event_types": dict(counts),
        "model_calls": len(models),
        "prompt_tokens": sum(int(item.get("prompt_tokens", 0)) for item in models),
        "completion_tokens": sum(int(item.get("completion_tokens", 0)) for item in models),
        "llm_cost_estimate_usd": round(sum(estimates), 8) if estimates else None,
        "llm_cost_note": "Estimated from configured per-million token rates." if estimates else "Token usage is tracked; configure per-million Groq token rates in .env to estimate cost.",
        "tool_calls": len(tools),
        "tool_failures": sum(not item.get("success", False) for item in tools),
        "sql_calls": len(sql),
        "sql_successes": sum(bool(item.get("success")) for item in sql),
        "rag_calls": len(rag),
        "rag_citations": sum(int(item.get("citation_count", 0)) for item in rag),
        "report_events": counts.get("report_generation", 0),
        "average_tool_duration_ms": round(sum(durations) / len(durations), 2) if durations else 0,
    }
