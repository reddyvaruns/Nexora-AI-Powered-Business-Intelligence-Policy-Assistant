"""Reusable, deterministic metrics for RAG, SQL, orchestration and report checks."""
from math import isclose


def retrieval_precision_recall(retrieved_ids: list[str], relevant_ids: list[str], k: int | None = None) -> dict:
    ranked = retrieved_ids[:k] if k is not None else retrieved_ids
    relevant = set(relevant_ids)
    hits = sum(item in relevant for item in ranked)
    return {
        "precision": hits / len(ranked) if ranked else 0.0,
        "recall": hits / len(relevant) if relevant else 0.0,
        "hits": hits,
        "retrieved": len(ranked),
        "relevant": len(relevant),
    }


def citation_accuracy(citations: list[dict], retrieved_sources: list[dict]) -> dict:
    valid = {(item.get("source"), item.get("page")) for item in retrieved_sources if isinstance(item, dict)}
    correct = sum((item.get("source"), item.get("page")) in valid for item in citations if isinstance(item, dict))
    total = len(citations)
    return {"accuracy": correct / total if total else 1.0, "correct": correct, "total": total}


def faithfulness_ratio(supported_claims: int, total_claims: int) -> float:
    if total_claims < 0 or supported_claims < 0 or supported_claims > total_claims:
        raise ValueError("Claim counts must satisfy 0 <= supported_claims <= total_claims.")
    return supported_claims / total_claims if total_claims else 1.0


def sql_execution_success(results: list[dict]) -> float:
    return sum(bool(item.get("success")) for item in results) / len(results) if results else 0.0


def sql_result_matches(actual, expected, tolerance: float = 1e-6) -> bool:
    if isinstance(expected, bool) or expected is None:
        return actual == expected
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return isclose(float(actual), float(expected), rel_tol=tolerance, abs_tol=tolerance)
        except (TypeError, ValueError):
            return False
    if isinstance(expected, dict):
        return isinstance(actual, dict) and actual.keys() == expected.keys() and all(sql_result_matches(actual[key], value, tolerance) for key, value in expected.items())
    if isinstance(expected, (list, tuple)):
        return isinstance(actual, (list, tuple)) and len(actual) == len(expected) and all(sql_result_matches(a, e, tolerance) for a, e in zip(actual, expected))
    return actual == expected


def metric_consistency(actual: dict[str, float], expected: dict[str, float], tolerance: float = 1e-6) -> dict:
    checked = set(actual) & set(expected)
    matches = {key: sql_result_matches(actual[key], expected[key], tolerance) for key in checked}
    return {"accuracy": sum(matches.values()) / len(matches) if matches else 0.0, "matches": matches, "missing": sorted(set(expected) - set(actual))}


def orchestration_accuracy(cases: list[dict]) -> dict:
    if not cases:
        return {"accuracy": 0.0, "correct": 0, "total": 0}
    correct = sum(item.get("actual") == item.get("expected") for item in cases)
    return {"accuracy": correct / len(cases), "correct": correct, "total": len(cases)}


def report_quality(report: dict, required_fields: tuple[str, ...] = ("executive_summary", "business_question", "data_sources", "methodology", "assumptions", "citations", "rows")) -> dict:
    missing = [name for name in required_fields if name not in report or report[name] is None]
    return {"completeness": 1 - len(missing) / len(required_fields) if required_fields else 1.0, "missing": missing, "numeric_claims_verified": bool(report.get("numeric_claims_verified")), "citation_count": len(report.get("citations", []))}
