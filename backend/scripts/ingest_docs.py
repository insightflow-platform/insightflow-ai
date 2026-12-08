"""Loads docs/business/*.md into app.doc_chunks (full-text always; Gemini embeddings when GEMINI_API_KEY is set).

    python backend/scripts/ingest_docs.py
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
ROOT = BACKEND.parent

from app.core import db  # noqa: E402
from app.services import rag  # noqa: E402


def main() -> None:
    db.init_pools()
    try:
        paths = sorted((ROOT / "docs" / "business").glob("*.md"))
        print(rag.ingest(paths, ROOT))
        for q in ("cancellation rate", "what does last week mean", "estimated margin"):
            r = rag.search(q, 2)
            print(f"{q!r} -> {r['mode']}: {[x['title'] for x in r['results']]}")
    finally:
        db.close_pools()


if __name__ == "__main__":
    main()
