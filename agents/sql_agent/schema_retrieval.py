"""
schema_retrieval.py - index table descriptions in Qdrant and fetch only the
tables relevant to a question (plus tables they reference via foreign keys).

Also holds the small Qdrant/embedding helpers reused by metric_definitions.py.
"""
import os
import uuid
from functools import lru_cache

from dotenv import load_dotenv
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

from .database_operations import describe_schema

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
SCHEMA_COLLECTION = os.getenv("SCHEMA_COLLECTION", "nexora_schema")
SCHEMA_TOP_K = int(os.getenv("SCHEMA_TOP_K", 8))
QDRANT_TIMEOUT_SECONDS = int(os.getenv("QDRANT_TIMEOUT_SECONDS", 120))
QDRANT_BATCH_SIZE = int(os.getenv("QDRANT_BATCH_SIZE", 16))
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


# ---------- Shared helpers ----------
@lru_cache(maxsize=1)
def get_embedder() -> SentenceTransformer:
    return SentenceTransformer(EMBED_MODEL)


@lru_cache(maxsize=1)
def get_qdrant() -> QdrantClient:
    if not QDRANT_URL:
        raise RuntimeError("QDRANT_URL is missing in .env")
    return QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=QDRANT_TIMEOUT_SECONDS)


def _point_id(collection: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{collection}:{key}"))


def index_documents(collection: str, docs: list[dict]) -> int:
    """Upsert stable schema/metric document ids without deleting an existing collection."""
    if not docs:
        return 0
    client = get_qdrant()
    vectors = get_embedder().encode(
        [d["text"] for d in docs], batch_size=32, normalize_embeddings=True
    )
    if not client.collection_exists(collection):
        client.create_collection(
            collection,
            vectors_config=VectorParams(size=vectors.shape[1], distance=Distance.COSINE),
        )
    points = [
        PointStruct(id=_point_id(collection, d["key"]), vector=v.tolist(), payload=d)
        for d, v in zip(docs, vectors)
    ]
    for i in range(0, len(points), QDRANT_BATCH_SIZE):
        client.upsert(collection, points=points[i : i + QDRANT_BATCH_SIZE])
    return len(points)


def search_documents(
    collection: str, query: str, k: int, min_score: float | None = None
) -> list[dict]:
    client = get_qdrant()
    if not client.collection_exists(collection):
        return []
    vec = get_embedder().encode(QUERY_PREFIX + query, normalize_embeddings=True).tolist()
    hits = client.query_points(
        collection, query=vec, limit=k, with_payload=True, score_threshold=min_score
    ).points
    return [h.payload for h in hits]


def fetch_documents(collection: str, keys: list[str]) -> list[dict]:
    ids = [_point_id(collection, k) for k in keys]
    return [p.payload for p in get_qdrant().retrieve(collection, ids=ids, with_payload=True)]


# ---------- Schema documents ----------
def table_to_text(t: dict) -> str:
    head = f"TABLE {t['table']}" + (f" -- {t['comment']}" if t.get("comment") else "")
    lines = [head]
    for c in t["columns"]:
        extra = []
        if c["pk"]:
            extra.append("PK")
        if c.get("comment"):
            extra.append(c["comment"])
        if c.get("samples"):
            extra.append("e.g. " + ", ".join(repr(s) for s in c["samples"]))
        suffix = f" -- {'; '.join(extra)}" if extra else ""
        lines.append(f"  {c['name']} {c['type']}{suffix}")
    for fk in t["foreign_keys"]:
        lines.append(
            f"  FK ({', '.join(fk['columns'])}) -> "
            f"{fk['ref_table']}({', '.join(fk['ref_columns'])})"
        )
    return "\n".join(lines)


def index_schema() -> int:
    """(Re)index every table/view. Run again whenever the DB schema changes."""
    _full_schema_text.cache_clear()
    docs = [
        {
            "key": t["table"],
            "table": t["table"],
            "text": table_to_text(t),
            "fks": [fk["ref_table"] for fk in t["foreign_keys"]],
        }
        for t in describe_schema()
    ]
    return index_documents(SCHEMA_COLLECTION, docs)


@lru_cache(maxsize=1)
def _full_schema_text() -> str:
    return "\n\n".join(table_to_text(t) for t in describe_schema())


def get_schema_context(question: str, k: int = SCHEMA_TOP_K) -> str:
    """Schema text for the top-k relevant tables (+ FK-referenced tables for joins)."""
    try:
        hits = search_documents(SCHEMA_COLLECTION, question, k)
    except Exception:
        hits = []
    if not hits:  # not indexed yet (or Qdrant unreachable) -> use the full schema
        return _full_schema_text()
    docs = {h["table"]: h for h in hits}
    extra = {fk for h in hits for fk in h["fks"]} - docs.keys()
    if extra:
        for d in fetch_documents(SCHEMA_COLLECTION, sorted(extra)):
            docs[d["table"]] = d
    return "\n\n".join(d["text"] for d in docs.values())
