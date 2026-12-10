"""Recognize requests that must not be treated as read-only BI questions."""
import re


_CHANGE = re.compile(
    r"^\s*(?:please\s+)?(?:delete|update|modify|insert|remove|drop|truncate|alter|change)(?:\s|$)|"
    r"\b(?:can|could|please|want(?:\s+to)?|need(?:\s+to)?|would\s+like\s+to)\s+(?:you\s+)?"
    r"(?:delete|update|modify|insert|remove|drop|truncate|alter|change)\b|"
    r"\b(?:delete|update|modify|insert|remove|drop|truncate|alter|change)\s+"
    r"(?!(?:to|for|from|about|on|with|in|regarding)\b)"
    r"(?:(?:the|a|an|this|that|these|those|my|our|their)\s+)?[a-z0-9_]",
    re.I,
)


def is_database_change_request(query: str) -> bool:
    """Return true when a request asks to mutate or remove stored data."""
    return bool(_CHANGE.search(query or ""))
