"""
rag.py - answer-time retrieval for company policies

question -> Hybrid search (BM25 keyword + Qdrant semantic, fused with RRF)
         -> Cross-encoder reranker (bge-reranker-base)
         -> top RERANK_TOP_N chunks (text, source, page, type, scores)

Usage:
  from rag import retrieve, format_context
  docs = retrieve("How many casual leaves per year?")
  context = format_context(docs)        # ready to paste into the LLM prompt

  python rag.py "How many casual leaves per year?"
"""
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from qdrant_client import QdrantClient
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder, SentenceTransformer

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
COLLECTION = os.getenv("COMPANY_COLLECTION", "nexora_company")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
RERANK_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-base")
TOP_K = int(os.getenv("RETRIEVAL_TOP_K", 15))
RERANK_TOP_N = int(os.getenv("RERANK_TOP_N", 5))

STORE = Path("index_store/chunks.json")  # written by ingestion_pipeline.py
RRF_K = 60
# bge models: instruction prefix is for queries only, never for documents
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
FIELDS = ("id", "text", "source", "page", "type")


def tokenize(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


# ---------- Cached models / clients ----------
@lru_cache(maxsize=1)
def _embedder() -> SentenceTransformer:
    return SentenceTransformer(EMBED_MODEL)


@lru_cache(maxsize=1)
def _reranker() -> CrossEncoder:
    return CrossEncoder(RERANK_MODEL, max_length=512)


@lru_cache(maxsize=1)
def _client() -> QdrantClient:
    return QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)


# ---------- Keyword search (BM25) ----------
class _BM25Index:
    """BM25 over chunks.json; rebuilds automatically when new PDFs are ingested."""

    def __init__(self):
        self.mtime = None
        self.chunks: list[dict] = []
        self.bm25 = None

    def _refresh(self) -> None:
        mtime = STORE.stat().st_mtime if STORE.exists() else None
        if mtime == self.mtime:
            return
        self.mtime = mtime
        self.chunks = json.loads(STORE.read_text(encoding="utf-8")) if mtime else []
        self.bm25 = (
            BM25Okapi([tokenize(c["text"]) for c in self.chunks]) if self.chunks else None
        )

    def search(self, query: str, k: int) -> list[dict]:
        self._refresh()
        if self.bm25 is None:
            return []
        scores = self.bm25.get_scores(tokenize(query))
        top = np.argsort(scores)[::-1][:k]
        return [self.chunks[i] for i in top if scores[i] > 0]


_bm25 = _BM25Index()


def keyword_search(query: str, k: int = TOP_K) -> list[dict]:
    return _bm25.search(query, k)


# ---------- Semantic search (Qdrant) ----------
def semantic_search(query: str, k: int = TOP_K) -> list[dict]:
    client = _client()
    if not client.collection_exists(COLLECTION):
        return []
    vec = _embedder().encode(QUERY_PREFIX + query, normalize_embeddings=True).tolist()
    hits = client.query_points(COLLECTION, query=vec, limit=k, with_payload=True).points
    return [{"id": str(h.id), **h.payload} for h in hits]


# ---------- Hybrid search (Reciprocal Rank Fusion) ----------
def hybrid_search(query: str, k: int = TOP_K) -> list[dict]:
    fused: dict[str, float] = {}
    docs: dict[str, dict] = {}
    for results in (keyword_search(query, k), semantic_search(query, k)):
        for rank, d in enumerate(results, start=1):
            docs.setdefault(d["id"], d)
            fused[d["id"]] = fused.get(d["id"], 0.0) + 1.0 / (RRF_K + rank)
    top = sorted(fused, key=fused.get, reverse=True)[:k]
    return [
        {**{f: docs[i].get(f) for f in FIELDS}, "rrf_score": fused[i]} for i in top
    ]


# ---------- Cross-encoder reranker ----------
def rerank(query: str, docs: list[dict], top_n: int = RERANK_TOP_N) -> list[dict]:
    if not docs:
        return []
    scores = _reranker().predict([(query, d["text"]) for d in docs])
    ranked = [{**d, "rerank_score": float(s)} for d, s in zip(docs, scores)]
    return sorted(ranked, key=lambda d: d["rerank_score"], reverse=True)[:top_n]


# ---------- Public API ----------
def retrieve(query: str, top_k: int = TOP_K, top_n: int = RERANK_TOP_N) -> list[dict]:
    """Hybrid search (top_k candidates) -> cross-encoder rerank -> top_n chunks."""
    query = (query or "").strip()
    if not query:
        return []
    return rerank(query, hybrid_search(query, top_k), top_n)


def format_context(docs: list[dict]) -> str:
    """Numbered, source-tagged context block for the LLM prompt."""
    return "\n\n".join(
        f"[{i}] (Source: {d['source']}, page {d['page']})\n{d['text']}"
        for i, d in enumerate(docs, start=1)
    )


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or input("Question: ")
    results = retrieve(q)
    if not results:
        print("No results. Upload and ingest a policy PDF first.")
    for i, d in enumerate(results, start=1):
        print(
            f"\n[{i}] {d['source']} | page {d['page']} | {d['type']} | "
            f"rerank={d['rerank_score']:.3f} | rrf={d['rrf_score']:.4f}\n{d['text']}"
        )
