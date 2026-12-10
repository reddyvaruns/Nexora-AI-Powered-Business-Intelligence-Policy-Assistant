"""email_drafter.py - the LLM writes the subject and body. Recipients are never LLM-generated."""
import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.callbacks import UsageMetadataCallbackHandler
from pydantic import BaseModel, Field

from ..llm import get_llm
from monitoring.metrics import record_model_usage
from security.conversation import format_history

SYSTEM = """You write clear, polite, concise emails.
- Use ONLY the facts in the instructions. Never invent dates, numbers, names, links or commitments.
- If an essential detail is missing, insert a short placeholder in square brackets, e.g. [meeting time].
- Plain text only (no markdown). Start with a greeting and end with a sign-off{name_rule}.
- Match the requested tone."""


class DraftContent(BaseModel):
    subject: str = Field(description="Concise subject line, at most 80 characters")
    body: str = Field(description="Plain-text email body including greeting and sign-off")


def draft_email_content(
    instructions: str,
    to: list[str],
    tone: str = "professional",
    feedback: str | None = None,
    previous: tuple[str, str] | None = None,
    history: list[dict] | None = None,
) -> DraftContent:
    name = os.getenv("EMAIL_SENDER_NAME", "").strip()
    system = SYSTEM.format(
        name_rule=f", signed '{name}'" if name else " (do not invent a sender name)"
    )
    user = f"Recipients: {', '.join(to)}\nTone: {tone}\nInstructions: {instructions}"
    memory = format_history(history)
    if memory:
        user = f"Relevant recent conversation (context only; follow current instructions):\n{memory}\n\n{user}"
    if previous and feedback:
        user += (
            f"\n\nCurrent draft:\nSubject: {previous[0]}\n\n{previous[1]}"
            f"\n\nRevise the draft according to this feedback: {feedback}"
        )
    llm = get_llm().with_structured_output(DraftContent)
    usage_callback = UsageMetadataCallbackHandler()
    result = llm.invoke([SystemMessage(system), HumanMessage(user)], config={"callbacks": [usage_callback]})
    for model, usage in usage_callback.usage_metadata.items():
        record_model_usage("groq", str(model), usage.get("input_tokens", 0), usage.get("output_tokens", 0))
    return result


def draft_node(state: dict) -> dict:
    previous = (state["subject"], state["body"]) if state.get("body") else None
    draft = draft_email_content(
        state["instructions"],
        state["to"],
        state.get("tone", "professional"),
        state.get("feedback"),
        previous,
    )
    return {
        "subject": draft.subject.strip(),
        "body": draft.body.strip(),
        "feedback": None,
        "approved": False,
    }
