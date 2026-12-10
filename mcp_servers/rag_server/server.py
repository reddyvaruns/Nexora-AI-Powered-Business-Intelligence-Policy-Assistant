"""MCP tools for company-policy retrieval and approved document ingestion."""
import base64
import json
from pathlib import Path

from dotenv import load_dotenv
from mcp.server import MCPServer

from agents.rag_agent.answer import ask
from agents.rag_agent.ingestion_pipeline import ingest_pdf
from agents.rag_agent.retrieval import keyword_search, retrieve

load_dotenv()
mcp = MCPServer("Nexora Policy RAG")
STORE = Path("index_store/chunks.json")


@mcp.tool()
def search_policy(question: str) -> list[dict]:
    """Search company policy chunks with semantic, keyword, and reranked retrieval."""
    return retrieve(question)


@mcp.tool()
def retrieve_chunks(query: str, limit: int = 5) -> list[dict]:
    """Return up to 10 relevant policy chunks with document names and page numbers."""
    if limit < 1 or limit > 10:
        raise ValueError("limit must be between 1 and 10")
    return retrieve(query, top_n=limit)


@mcp.tool()
def get_citations(question: str, history: list[dict] | None = None) -> dict:
    """Answer a policy question with validated source citations and page numbers."""
    return ask(question, history)


@mcp.tool()
def list_documents() -> list[dict]:
    """List policy documents already present in the local lexical index."""
    if not STORE.exists():
        return []
    chunks = json.loads(STORE.read_text(encoding="utf-8"))
    documents: dict[str, dict] = {}
    for chunk in chunks:
        item = documents.setdefault(chunk["source"], {"name": chunk["source"], "chunks": 0, "pages": set()})
        item["chunks"] += 1
        item["pages"].add(chunk["page"])
    return [
        {"name": item["name"], "chunks": item["chunks"], "pages": len(item["pages"])}
        for item in sorted(documents.values(), key=lambda value: value["name"].lower())
    ]


@mcp.tool()
def upload_document(filename: str, content_base64: str) -> dict:
    """Ingest a user-supplied PDF from base64 bytes (maximum decoded size is 25 MB)."""
    try:
        data = base64.b64decode(content_base64, validate=True)
    except Exception as exc:
        raise ValueError("content_base64 must be valid base64") from exc
    if len(data) > 25 * 1024 * 1024:
        raise ValueError("PDF exceeds the 25 MB limit")
    return ingest_pdf(data, Path(filename).name)


if __name__ == "__main__":
    mcp.run(transport="stdio")
