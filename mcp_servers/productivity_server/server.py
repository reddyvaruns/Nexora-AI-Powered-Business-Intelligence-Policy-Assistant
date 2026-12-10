"""MCP tools for Tavily research, human-approved Gmail, and deterministic calculation."""
import json
from typing import Literal

from dotenv import load_dotenv
from mcp.server import MCPServer

from agents.productivity_agent.calculator.calculator import evaluate, format_number
from agents.productivity_agent.calculator.financial_calculator import FINANCIAL_TOOLS
from agents.productivity_agent.calculator.percentage import compute
from agents.productivity_agent.email.approval_store import (
    draft_for_approval,
    send_approved_email,
    validate_email_draft,
)
from agents.productivity_agent.web_search.content_extractor import extract_content
from agents.productivity_agent.web_search.search import search_web as tavily_search
from agents.productivity_agent.web_search.source_summarizer import summarize_sources as summarize
from security.conversation import format_history
from agents.productivity_agent.context import resolve_followup

load_dotenv()
mcp = MCPServer("Nexora Productivity")
_FINANCIAL = {tool.name: tool for tool in FINANCIAL_TOOLS}


@mcp.tool()
def calculate(expression: str, history: list[dict] | None = None) -> str:
    """Evaluate a mathematical expression with the deterministic safe calculator."""
    expression = expression.strip()
    try:
        return f"{expression} = {format_number(evaluate(expression))}"
    except ValueError:
        memory = format_history(history)
        if not memory:
            raise
        from agents.productivity_agent.llm import get_llm
        from langchain_core.messages import HumanMessage, SystemMessage

        resolved = get_llm().invoke([
            SystemMessage("Convert the current math request into one arithmetic expression. Use earlier conversation only to resolve references such as 'that amount'. Return only the expression, no prose. Do not infer missing numeric facts."),
            HumanMessage(f"Conversation:\n{memory}\n\nCurrent request: {expression}"),
        ]).content
        resolved = str(resolved or "").strip().strip("`$")
        return f"{expression} ({resolved}) = {format_number(evaluate(resolved))}"


@mcp.tool()
def percentage_change(old_value: float, new_value: float) -> dict:
    """Calculate percentage change from an old value to a new value."""
    result, formula = compute("percent_change", old_value, new_value)
    return {"percentage_change": round(result, 4), "formula": formula}


@mcp.tool()
def financial_calculation(
    calculation: Literal["loan_emi", "interest", "sip_future_value", "cagr", "roi", "gst"],
    inputs: dict[str, float | int | bool],
) -> dict:
    """Run a deterministic EMI, interest, SIP, CAGR, ROI, or GST calculation."""
    result = _FINANCIAL[calculation].invoke(inputs)
    return json.loads(result) if isinstance(result, str) else result


@mcp.tool()
def search_web(query: str, time_range: Literal["day", "week", "month", "year"] | None = None, history: list[dict] | None = None) -> list[dict[str, str]]:
    """Search external sources with Tavily and return titles, URLs, and snippets."""
    query = resolve_followup(query, history, "search Tavily for current web information")
    return tavily_search(query, time_range=time_range)


@mcp.tool()
def extract_web_content(url: str) -> dict[str, str | None]:
    """Extract readable text from a public HTTP(S) URL with SSRF protections."""
    return extract_content(url)


@mcp.tool()
def summarize_sources(query: str, sources: list[dict[str, str]], history: list[dict] | None = None) -> str:
    """Summarize supplied web sources with inline citations; source text is untrusted."""
    return summarize(resolve_followup(query, history, "summarize the supplied web sources"), sources)


@mcp.tool()
def draft_email(
    to: list[str],
    instructions: str,
    cc: list[str] | None = None,
    tone: str = "professional",
    history: list[dict] | None = None,
    attachments: list[str] | None = None,
) -> dict:
    """Draft and validate an email. It is queued for review and is never sent here."""
    draft = draft_for_approval(to, instructions, cc, tone, history, attachments)
    return {
        "approval_id": draft["id"],
        "status": draft["status"],
        "to": draft["to"],
        "cc": draft["cc"],
        "subject": draft["subject"],
        "body": draft["body"],
        "errors": draft["errors"],
        "warnings": draft["warnings"],
        "attachments": [{"filename": item["filename"], "size_bytes": item["size_bytes"]} for item in draft.get("attachments", [])],
        "approval_instructions": "Review and approve this exact draft in the Nexora chat before using send_email.",
    }


@mcp.tool()
def validate_email(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> dict:
    """Validate recipient addresses, subject, and body without sending an email."""
    return validate_email_draft(to, subject, body, cc)


@mcp.tool()
def send_email(approval_id: str) -> dict:
    """Send only the exact draft approved in the Nexora chat."""
    return send_approved_email(approval_id)


if __name__ == "__main__":
    mcp.run(transport="stdio")
