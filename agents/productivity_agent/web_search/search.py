"""Tavily web search, page extraction, and cited source summaries."""
import os
from typing import Literal

from langchain_core.tools import tool

from .content_extractor import extract_many
from .source_summarizer import summarize_sources

_TIME = {"day": "day", "week": "week", "month": "month", "year": "year"}


def search_web(query: str, max_results: int = 5, time_range: str | None = None) -> list[dict]:
    """Returns [{'title', 'url', 'snippet'}]."""
    from tavily import TavilyClient

    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY is missing in .env")
    raw = TavilyClient(api_key=api_key).search(
        query=query,
        max_results=max_results,
        time_range=_TIME.get(time_range),
        include_answer=False,
    )
    return [
        {"title": item.get("title", ""), "url": item["url"], "snippet": item.get("content", "")}
        for item in raw.get("results", [])
        if item.get("url")
    ]


@tool
def web_search(query: str, time_range: Literal["day", "week", "month", "year"] | None = None) -> str:
    """Search the web for current or external information (news, prices, recent events, facts
    that may have changed). Returns a short cited summary and numbered sources.
    Use time_range for recent topics."""
    max_results = int(os.getenv("WEB_MAX_RESULTS", 5))
    read_top = int(os.getenv("WEB_READ_TOP", 3))
    results = search_web(query, max_results, time_range)
    if not results:
        return "No search results found."
    pages = extract_many([r["url"] for r in results[:read_top]])
    sources = [{**r, "text": pages.get(r["url"], {}).get("text", "")} for r in results]
    return summarize_sources(query, sources)
