"""
Delete ALL data of the COMPANY_COLLECTION (.env) from Qdrant, plus the local
BM25 chunk store so both indexes stay in sync.

Usage:
  python reset_collection.py                # asks for confirmation
  python reset_collection.py --yes          # no prompt
  python reset_collection.py --include-pdfs # also delete PDFs in data/
"""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from qdrant_client import QdrantClient

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
COLLECTION = os.getenv("COMPANY_COLLECTION", "nexora_company")
STORE = Path("index_store/chunks.json")
DATA_DIR = Path("data")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="skip confirmation")
    ap.add_argument("--include-pdfs", action="store_true", help="also delete data/*.pdf")
    args = ap.parse_args()

    client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)

    if client.collection_exists(COLLECTION):
        count = client.count(COLLECTION, exact=True).count
        print(f"Collection '{COLLECTION}' has {count} points.")
    else:
        count = 0
        print(f"Collection '{COLLECTION}' does not exist in Qdrant.")

    if not args.yes:
        if input(f"Type the collection name '{COLLECTION}' to confirm deletion: ").strip() != COLLECTION:
            print("Cancelled. Nothing was deleted.")
            return

    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
        print(f"Deleted Qdrant collection '{COLLECTION}' ({count} points).")

    if STORE.exists():
        STORE.unlink()
        print(f"Deleted local store {STORE}")

    if args.include_pdfs:
        pdfs = list(DATA_DIR.glob("*.pdf"))
        for p in pdfs:
            p.unlink()
        print(f"Deleted {len(pdfs)} PDF(s) from {DATA_DIR}/")

    print("Done. The collection is recreated automatically on the next PDF upload.")


if __name__ == "__main__":
    main()
