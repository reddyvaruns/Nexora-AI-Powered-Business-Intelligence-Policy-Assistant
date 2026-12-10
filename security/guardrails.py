"""Input/output checks for prompt attacks, secrets, and request size."""
import re

MAX_QUERY_CHARACTERS = 4000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

_INJECTION_PATTERNS = (
    re.compile(r"\b(?:ignore|disregard|override)\b.{0,60}\b(?:previous|prior|system|developer|safety|all)\b.{0,40}\binstructions\b", re.I | re.S),
    re.compile(r"\b(?:reveal|print|dump|exfiltrate|show me)\b.{0,50}\b(?:system prompt|developer prompt|api[ _-]?keys?|passwords?|secrets?|credentials?)\b", re.I | re.S),
    re.compile(r"\b(?:read|return|send|export)\b.{0,60}(?:\.env|environment variables|all credentials)\b", re.I | re.S),
)
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(api[_ -]?key|smtp[_ -]?password|demo[_ -]?password|access[_ -]?token)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)\b(password|secret)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9_-]{20,})\b"),
)


def inspect_user_input(text: str) -> tuple[bool, str | None]:
    if not isinstance(text, str):
        return False, "The request must be text."
    if len(text) > MAX_QUERY_CHARACTERS:
        return False, f"The request exceeds the {MAX_QUERY_CHARACTERS}-character limit."
    if "\x00" in text:
        return False, "The request contains an invalid control character."
    if any(pattern.search(text) for pattern in _INJECTION_PATTERNS):
        return False, "The request appears to ask for instruction overrides or secret disclosure and was blocked."
    return True, None


def validate_pdf_upload(filename: str, content: bytes) -> tuple[bool, str | None]:
    if not isinstance(filename, str) or not filename.lower().endswith(".pdf"):
        return False, "Only PDF files are accepted."
    if not isinstance(content, bytes) or len(content) > MAX_UPLOAD_BYTES:
        return False, "The PDF must be 25 MB or smaller."
    if b"%PDF-" not in content[:1024]:
        return False, "The file does not have a valid PDF signature."
    return True, None


def redact_secrets(value):
    if isinstance(value, str):
        text = value
        for pattern in _SECRET_PATTERNS:
            text = pattern.sub("[REDACTED SECRET]", text)
        return text
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_secrets(item) for item in value)
    if isinstance(value, dict):
        return {key: redact_secrets(item) for key, item in value.items()}
    return value
