"""
Email workflow (LangGraph):  draft -> validate -> human approval -> send

  approve        -> validate again -> send
  edit           -> user-supplied changes -> validate -> send
  revise + text  -> back to the drafter with the feedback -> approval again
  reject/other   -> end, nothing sent
"""
from functools import lru_cache
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph

from .email_drafter import draft_node
from .email_sender import send_node
from .email_validator import after_approval, after_validate, approval_node, validate_node


class EmailState(TypedDict, total=False):
    instructions: str
    to: list[str]
    cc: list[str]
    tone: str
    subject: str
    body: str
    feedback: str | None
    approved: bool
    revisions: int
    errors: list[str]
    warnings: list[str]
    status: str
    result: str


def build_email_graph(checkpointer=None):
    """Without a checkpointer the graph inherits the parent graph's (needed for interrupts)."""
    g = StateGraph(EmailState)
    g.add_node("draft", draft_node)
    g.add_node("validate", validate_node)
    g.add_node("approval", approval_node)
    g.add_node("send", send_node)
    g.add_edge(START, "draft")
    g.add_edge("draft", "validate")
    g.add_conditional_edges("validate", after_validate, {"send": "send", "approval": "approval", END: END})
    g.add_conditional_edges("approval", after_approval, {"validate": "validate", "draft": "draft", END: END})
    g.add_edge("send", END)
    return g.compile(checkpointer=checkpointer)


@lru_cache(maxsize=1)
def _graph():
    return build_email_graph()


@tool
def compose_email(
    to: list[str],
    instructions: str,
    cc: list[str] | None = None,
    tone: str = "professional",
    config: RunnableConfig = None,
) -> str:
    """Draft an email and send it ONLY after the human user reviews and approves it.
    The user is shown the draft and can approve, edit, request changes or reject.
    `to` must be real email addresses given by the user; never guess them.
    `instructions` describe what the email should say. Never claim an email was
    sent unless this tool's result says so."""
    if not to:
        return "Error: a recipient email address is required. Ask the user for it."
    out = _graph().invoke(
        {"instructions": instructions, "to": to, "cc": cc or [], "tone": tone, "revisions": 0},
        config,
    )
    return out.get("result") or "No result."
