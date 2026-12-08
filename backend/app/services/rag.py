"""RAG over business documents: Gemini embeddings in pgvector + Postgres full-text, fused.

Without GEMINI_API_KEY the index still works (full-text only), so the agent never loses
access to the data dictionary.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import httpx

from app.core import db
from app.core.config import get_settings

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"


def chunk_markdown(text: str, max_chars: int = 1400) -> list[tuple[str, str]]:
    """Split on level-2/3 headings; long sections are split on blank lines. Returns (title, body)."""
    doc_title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), "Document")
    sections = re.split(r"(?m)^(?=#{2,3} )", text)
    out: list[tuple[str, str]] = []
    for sec in sections:
        sec = sec.strip()
        if not sec or sec.startswith("# "):
            sec = re.sub(r"(?m)^# .*$", "", sec).strip()
            if not sec:
                continue
        head = sec.splitlines()[0].lstrip("#").strip() if sec.startswith("#") else doc_title
        title = f"{doc_title} > {head}" if head != doc_title else doc_title
        buf = ""
        for para in re.split(r"\n\s*\n", sec):
            if len(buf) + len(para) > max_chars and buf:
                out.append((title, buf.strip()))
                buf = ""
            buf += para + "\n\n"
        if buf.strip():
            out.append((title, buf.strip()))
    return out


def _normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]] | None:
    s = get_settings()
    if not s.gemini_api_key or not texts:
        return None
    out: list[list[float]] = []
    for i in range(0, len(texts), 50):
        batch = texts[i: i + 50]
        body = {"requests": [{"model": f"models/{s.gemini_embed_model}", "content": {"parts": [{"text": t}]},
                              "taskType": task, "outputDimensionality": s.embed_dim} for t in batch]}
        r = httpx.post(GEMINI_URL.format(model=s.gemini_embed_model), json=body, timeout=60,
                       headers={"x-goog-api-key": s.gemini_api_key})
        r.raise_for_status()
        out += [_normalise(e["values"]) for e in r.json()["embeddings"]]
    return out


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def ingest(paths: list[Path], root: Path) -> dict:
    chunks: list[tuple[str, int, str, str]] = []
    for p in paths:
        src = p.relative_to(root).as_posix()
        for i, (title, body) in enumerate(chunk_markdown(p.read_text(encoding="utf-8"))):
            chunks.append((src, i, title, body))
    vectors = None
    try:
        vectors = embed([f"{t}\n{b}" for _, _, t, b in chunks])
    except httpx.HTTPError as exc:
        print(f"Gemini embedding failed, storing full-text only: {exc}")
    db.execute("DELETE FROM app.doc_chunks WHERE source = ANY(%s)", ([c[0] for c in chunks],))
    for n, (src, i, title, body) in enumerate(chunks):
        db.execute("""INSERT INTO app.doc_chunks (source, chunk_index, title, content, embedding)
                      VALUES (%s, %s, %s, %s, %s::extensions.vector)""",
                   (src, i, title, body, _vec(vectors[n]) if vectors else None))
    return {"documents": len(paths), "chunks": len(chunks), "embedded": bool(vectors)}


def search(query: str, k: int = 4) -> dict:
    query = (query or "").strip()[:500]
    if not query:
        return {"mode": "none", "results": []}
    fts = db.fetch_all(
        """SELECT chunk_id, source, title, content, ts_rank(tsv, q) AS score
           FROM app.doc_chunks, websearch_to_tsquery('english', %s) q
           WHERE tsv @@ q ORDER BY score DESC LIMIT 10""", (query,))
    if not fts:  # OR-query fallback: any significant word
        words = [w for w in re.findall(r"[A-Za-z]{3,}", query)][:8]
        if words:
            fts = db.fetch_all(
                """SELECT chunk_id, source, title, content, ts_rank(tsv, q) AS score
                   FROM app.doc_chunks, to_tsquery('english', %s) q
                   WHERE tsv @@ q ORDER BY score DESC LIMIT 10""", (" | ".join(words),))
    vec_rows: list[dict] = []
    mode = "fulltext"
    try:
        qv = embed([query], task="RETRIEVAL_QUERY")
    except httpx.HTTPError:
        qv = None
    if qv:
        vec_rows = db.fetch_all(
            """SELECT chunk_id, source, title, content, 1 - (embedding <=> %s::extensions.vector) AS score
               FROM app.doc_chunks WHERE embedding IS NOT NULL
               ORDER BY embedding <=> %s::extensions.vector LIMIT 10""", (_vec(qv[0]), _vec(qv[0])))
        mode = "hybrid" if vec_rows else "fulltext"
    # reciprocal rank fusion
    scores: dict[int, float] = {}
    rows: dict[int, dict] = {}
    for lst in (vec_rows, fts):
        for rank, r in enumerate(lst):
            scores[r["chunk_id"]] = scores.get(r["chunk_id"], 0) + 1 / (60 + rank)
            rows[r["chunk_id"]] = r
    best = sorted(scores, key=lambda c: -scores[c])[:k]
    return {"mode": mode, "results": [{"source": rows[c]["source"], "title": rows[c]["title"],
                                       "content": rows[c]["content"], "score": round(scores[c], 5)} for c in best]}
