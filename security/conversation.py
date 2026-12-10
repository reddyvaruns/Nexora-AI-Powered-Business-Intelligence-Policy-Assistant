"""Bound and normalize recent chat turns before sharing them with an agent."""
from typing import Any


MAX_HISTORY_MESSAGES = 12
MAX_MESSAGE_CHARS = 1200


def normalize_history(history: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    """Keep only recent user/assistant text; discard traces and arbitrary payloads."""
    if not isinstance(history, list):
        return []
    normalized = []
    for item in history[-MAX_HISTORY_MESSAGES:]:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            continue
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            normalized.append({"role": item["role"], "content": content.strip()[:MAX_MESSAGE_CHARS]})
    return normalized


def format_history(history: list[dict[str, Any]] | None) -> str:
    """Format normalized history for a specialist agent prompt."""
    return "\n".join(f"{item['role']}: {item['content']}" for item in normalize_history(history))
