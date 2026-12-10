"""
Ingestion pipeline: uploaded policy PDF -> text + tables -> chunks -> embeddings
                    -> Qdrant (semantic) + local chunks.json (BM25 keyword)

- Normal text : extracted outside table regions, split with a recursive splitter
- Tables      : extracted as Markdown, split by rows with the header repeated
                in every chunk, so each chunk is self-contained
- Idempotent  : same file is skipped; changed file with same name is replaced
"""
import hashlib
import json
import os
import uuid
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import pdfplumber
from dotenv import load_dotenv
from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointIdsList, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer
from security.guardrails import validate_pdf_upload

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
COLLECTION = os.getenv("COMPANY_COLLECTION", "nexora_company")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", 500))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", 100))
TABLE_CHUNK_SIZE = int(os.getenv("TABLE_CHUNK_SIZE", 1000))
QDRANT_TIMEOUT_SECONDS = int(os.getenv("QDRANT_TIMEOUT_SECONDS", 120))
QDRANT_BATCH_SIZE = int(os.getenv("QDRANT_BATCH_SIZE", 16))

DATA_DIR = Path("data")
STORE = Path("index_store/chunks.json")  # read by the BM25 retriever
PIPELINE_VERSION = 3  # bump when extraction logic changes -> forces re-ingest


# ---------- Cached resources ----------
@lru_cache(maxsize=1)
def _embedder() -> SentenceTransformer:
    return SentenceTransformer(EMBED_MODEL)


@lru_cache(maxsize=1)
def _client() -> QdrantClient:
    return QdrantClient(
        url=QDRANT_URL,
        api_key=QDRANT_API_KEY,
        timeout=QDRANT_TIMEOUT_SECONDS,
    )


# ---------- Local chunk store ----------
def _load_store() -> list[dict]:
    if STORE.exists():
        return json.loads(STORE.read_text(encoding="utf-8"))
    return []


def _save_store(chunks: list[dict]) -> None:
    STORE.parent.mkdir(exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE)  # atomic swap


# ---------- Table helpers ----------
def _clean(cell) -> str:
    return " ".join(str(cell).split()).replace("|", "/") if cell else ""


def _table_rows(raw) -> list[list[str]] | None:
    """Clean a raw table; return None for false positives (needs >=2 rows, >=2 cols)."""
    rows = [[_clean(c) for c in r] for r in raw]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2 or max(len(r) for r in rows) < 2:
        return None
    width = max(len(r) for r in rows)
    return [r + [""] * (width - len(r)) for r in rows]


def _md_row(row: list[str]) -> str:
    return "| " + " | ".join(row) + " |"


def chunk_table(rows: list[list[str]]) -> list[str]:
    """Split a table by rows; the header is repeated in every chunk."""
    header = [_md_row(rows[0]), "|" + " --- |" * len(rows[0])]
    chunks, cur = [], []
    for row in rows[1:]:
        line = _md_row(row)
        if cur and len("\n".join(header + cur + [line])) > TABLE_CHUNK_SIZE:
            chunks.append("\n".join(header + cur))
            cur = []
        cur.append(line)
    if cur:
        chunks.append("\n".join(header + cur))
    return chunks


def _inside(obj: dict, bbox: tuple) -> bool:
    x0, top, x1, bottom = bbox
    cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return x0 <= cx <= x1 and top <= cy <= bottom


# ---------- Steps ----------
def extract_pages(data: bytes) -> list[dict]:
    """Return [{'page': n, 'text': str, 'tables': [rows, ...]}] for non-empty pages."""
    try:
        pdf = pdfplumber.open(BytesIO(data))
    except Exception as e:
        raise ValueError("Could not open PDF (corrupt or password-protected).") from e

    pages = []
    with pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            tables = []
            for t in page.find_tables():
                rows = _table_rows(t.extract())
                if rows:
                    tables.append((t.bbox, rows))

            # Remove accepted table regions so table text isn't duplicated as prose
            bboxes = [b for b, _ in tables]
            body = (
                page.filter(
                    lambda o: o.get("object_type") != "char"
                    or not any(_inside(o, b) for b in bboxes)
                )
                if bboxes
                else page
            )
            text = (body.extract_text() or "").strip()
            if not text and not tables:
                try:
                    import pytesseract

                    text = pytesseract.image_to_string(page.to_image(resolution=250).original).strip()
                except ImportError as e:
                    raise RuntimeError(
                        "This PDF page appears scanned. Install pytesseract and the Tesseract OCR application to index it."
                    ) from e
                except Exception as e:
                    raise RuntimeError(
                        "OCR could not process this scanned PDF page. Check that Tesseract is installed and available on PATH."
                    ) from e
            if text or tables:
                pages.append(
                    {"page": page_no, "text": text, "tables": [r for _, r in tables]}
                )
    return pages


def chunk_pages(pages: list[dict], source: str, doc_hash: str) -> list[dict]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )
    chunks = []
    for p in pages:
        pieces = [("text", t) for t in splitter.split_text(p["text"])] if p["text"] else []
        for rows in p["tables"]:
            pieces += [("table", t) for t in chunk_table(rows)]
        for kind, piece in pieces:
            chunks.append(
                {
                    # deterministic id -> re-ingesting overwrites, never duplicates
                    "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{len(chunks)}")),
                    "text": piece,
                    "source": source,
                    "page": p["page"],
                    "type": kind,
                    "doc_hash": doc_hash,
                    "pipeline": PIPELINE_VERSION,
                }
            )
    return chunks


def _ensure_collection(dim: int) -> None:
    client = _client()
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            COLLECTION, vectors_config=VectorParams(size=dim, distance=Distance.COSINE)
        )


# ---------- Public API ----------
def ingest_pdf(data: bytes, filename: str, progress=None) -> dict:
    """
    Ingest one uploaded PDF.
    data     : raw bytes (Streamlit: uploaded_file.getvalue())
    filename : original name (Streamlit: uploaded_file.name)
    progress : optional callback(fraction: float, message: str)
    """
    notify = progress or (lambda *_: None)

    source = Path(filename).name  # strips any path components
    valid_upload, upload_error = validate_pdf_upload(source, data)
    if not valid_upload:
        raise ValueError(upload_error)
    if not QDRANT_URL:
        raise RuntimeError("QDRANT_URL is missing in .env")

    doc_hash = hashlib.sha256(data).hexdigest()
    store = _load_store()
    if any(
        c["source"] == source
        and c.get("doc_hash") == doc_hash
        and c.get("pipeline") == PIPELINE_VERSION
        for c in store
    ):
        return {"source": source, "status": "skipped (already ingested)", "chunks": 0}

    notify(0.1, "Extracting text and tables...")
    pages = extract_pages(data)
    if not pages:
        raise ValueError("No extractable text found (scanned PDF? needs OCR).")

    notify(0.3, "Chunking...")
    chunks = chunk_pages(pages, source, doc_hash)

    notify(0.4, f"Embedding {len(chunks)} chunks...")
    vectors = _embedder().encode(
        [c["text"] for c in chunks], batch_size=32, normalize_embeddings=True
    )

    notify(0.8, "Indexing in Qdrant...")
    _ensure_collection(vectors.shape[1])
    client = _client()

    old_ids = [c["id"] for c in store if c["source"] == source]

    points = [
        PointStruct(
            id=c["id"],
            vector=v.tolist(),
            payload={
                "text": c["text"],
                "source": c["source"],
                "page": c["page"],
                "type": c["type"],
                "doc_hash": c["doc_hash"],
                "pipeline": c["pipeline"],
            },
        )
        for c, v in zip(chunks, vectors)
    ]
    for i in range(0, len(points), QDRANT_BATCH_SIZE):
        client.upsert(COLLECTION, points=points[i : i + QDRANT_BATCH_SIZE])

    new_ids = {c["id"] for c in chunks}
    stale_ids = [point_id for point_id in old_ids if point_id not in new_ids]
    if stale_ids:
        client.delete(COLLECTION, points_selector=PointIdsList(points=stale_ids))

    # Persist only after Qdrant succeeded, so both indexes stay consistent
    raw_copy = DATA_DIR / "raw" / source
    if not (raw_copy.exists() and hashlib.sha256(raw_copy.read_bytes()).hexdigest() == doc_hash):
        upload_dir = DATA_DIR / "uploaded_documents"
        upload_dir.mkdir(parents=True, exist_ok=True)
        (upload_dir / source).write_bytes(data)
    _save_store([c for c in store if c["source"] != source] + chunks)

    notify(1.0, "Done")
    return {
        "source": source,
        "status": "replaced" if old_ids else "ingested",
        "pages": len(pages),
        "tables": sum(len(p["tables"]) for p in pages),
        "chunks": len(chunks),
    }
