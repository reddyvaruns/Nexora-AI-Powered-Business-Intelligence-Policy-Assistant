"""Small, auditable intent classifier for employee requests."""
from dataclasses import dataclass
import re
from security.data_change import is_database_change_request


@dataclass(frozen=True)
class Intent:
    name: str
    agents: list[str]
    confidence: float


_EMAIL = re.compile(r"\b(email|e-mail|draft|compose)\b", re.I)
_POLICY = re.compile(r"\b(policy|policies|handbook|leave|benefit|compliance|company rule)\b", re.I)
_BI = re.compile(r"\b(sales|revenue|customers?|products?|orders?|profits?|quarters?|monthly|business|transactions?|databases?|SQL)\b", re.I)
_WEB = re.compile(r"\b(search the web|web search|research|latest|current|news|online|internet)\b", re.I)
_CALC = re.compile(r"\b(calculate|calculation|compute|percentage|percent|what is\s+[-+\d(]|how much is\s+[-+\d(])\b", re.I)
_SEND = re.compile(r"\b(send|deliver)\b", re.I)
def classify_intent(query: str) -> Intent:
    """Classify common intents without an extra model round-trip or tool access."""
    policy = bool(_POLICY.search(query))
    business = bool(_BI.search(query))
    email = bool(_EMAIL.search(query))
    web = bool(_WEB.search(query))
    calc = bool(_CALC.search(query))
    if is_database_change_request(query):
        return Intent("database_change", ["sql"], 0.99)
    if email and business:
        return Intent("business_email", ["sql", "productivity"], 0.90)
    if email and _SEND.search(query):
        return Intent("email_send", ["productivity"], 0.88)
    if email:
        return Intent("email_draft", ["productivity"], 0.86)
    if web:
        return Intent("web_research", ["productivity"], 0.84)
    if policy and business:
        return Intent("combined", ["rag", "sql"], 0.91)
    if policy:
        return Intent("policy", ["rag"], 0.88)
    if business:
        return Intent("business_intelligence", ["sql"], 0.88)
    if calc:
        return Intent("calculation", ["productivity"], 0.84)
    return Intent("general", ["assistant"], 0.60)
