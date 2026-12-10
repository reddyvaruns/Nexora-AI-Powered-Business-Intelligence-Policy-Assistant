"""Offline handbook retrieval recall check against reviewed source pages."""
import json
from pathlib import Path

from agents.rag_agent.retrieval import keyword_search

DATASET = Path(__file__).parent / "datasets" / "policy_golden.json"


def run(k: int = 15) -> dict:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    cases = []
    for item in data["cases"]:
        retrieved = keyword_search(item["query"], k=k)
        pages = sorted({int(doc["page"]) for doc in retrieved if doc.get("source") == Path(data["source_file"]).name and doc.get("page") is not None})
        expected = set(item["expected_pages"])
        hits = expected & set(pages)
        cases.append({
            "id": item["id"],
            "expected_pages": sorted(expected),
            "retrieved_pages": pages,
            "page_recall": len(hits) / len(expected) if expected else 1.0,
            "success": expected.issubset(pages),
        })
    return {
        "dataset": data["dataset"],
        "retriever": "local BM25 keyword baseline",
        "top_k": k,
        "accuracy": sum(case["success"] for case in cases) / len(cases) if cases else 0.0,
        "cases": cases,
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
