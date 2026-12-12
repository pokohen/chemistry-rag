import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import sqlite_vec

from rag.config import Config
from rag.embed import Embedder


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    text: str
    locator: dict
    document_id: int
    filename: str
    bm25_rank: int | None
    vec_rank: int | None
    rrf: float


def fts_query(question: str) -> str:
    terms = re.findall(r"[0-9]+(?:\.[0-9]+)+|[^\W_]+", unicodedata.normalize("NFC", question))
    terms = [term.lower() for term in terms if len(term) >= 3]
    return " OR ".join(f'"{term}"' for term in dict.fromkeys(terms))


def reciprocal_rank_fusion(*rankings: list[int]) -> dict[int, float]:
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] += 1 / (60 + rank)
    return dict(scores)


def retrieve(
    conn: sqlite3.Connection,
    config: Config,
    embedder: Embedder,
    question: str,
    english_keywords: str = "",
) -> list[Hit]:
    if min(config.bm25_k, config.vec_k, config.final_k) < 1:
        raise ValueError("Retrieval limits must be positive.")
    model = dict(conn.execute("SELECT key, value FROM meta"))
    if model.get("embed_model") != embedder.model or model.get("embed_dim") != str(embedder.dim):
        raise ValueError("The database uses different embeddings. Reset and reindex before searching.")
    if not conn.execute("SELECT 1 FROM chunks LIMIT 1").fetchone():
        return []

    query = fts_query(f"{question} {english_keywords}")
    lexical = [
        row[0] for row in conn.execute(
            """SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?
               ORDER BY bm25(chunks_fts), rowid LIMIT ?""",
            (query, config.bm25_k),
        )
    ] if query else []
    vector = sqlite_vec.serialize_float32(embedder.embed([question])[0])
    semantic = [
        row[0] for row in conn.execute(
            """SELECT chunk_id, distance FROM chunks_vec
               WHERE embedding MATCH ? AND k = ? ORDER BY distance""",
            (vector, config.vec_k),
        )
    ]
    scores = reciprocal_rank_fusion(lexical, semantic)
    bm25_ranks = {chunk_id: rank for rank, chunk_id in enumerate(lexical, 1)}
    vec_ranks = {chunk_id: rank for rank, chunk_id in enumerate(semantic, 1)}

    hits = []
    for chunk_id in sorted(scores, key=lambda key: (-scores[key], key))[:config.final_k]:
        row = conn.execute(
            """SELECT c.text, c.locator, d.id, d.source_path FROM chunks AS c
               JOIN documents AS d ON d.id = c.document_id WHERE c.id = ?""",
            (chunk_id,),
        ).fetchone()
        chunk_text, locator, document_id, source = row
        hits.append(Hit(chunk_id, chunk_text, json.loads(locator), document_id, Path(source).name,
                        bm25_ranks.get(chunk_id), vec_ranks.get(chunk_id), scores[chunk_id]))
    return hits
