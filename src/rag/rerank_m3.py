"""Rerank with bge-m3's own scores (R10): dense + sparse + ColBERT.

Chunk vectors are computed at indexing time and stored in chunk_m3, so a
question costs one short forward pass (shared with the dense search through
the embedder's query cache) plus a few matrix products. Measured on the golden
set (R9) this ranks like bge-reranker-v2-m3 at a fraction of the time.
"""
import sqlite3
from dataclasses import replace

import numpy as np

from rag.embed import Embedder, M3Vectors
from rag.retrieve import Hit

# FlagEmbedding's "colbert+sparse+dense" weights, as measured in R9.
WEIGHTS = {"dense": 0.4, "sparse": 0.2, "colbert": 0.4}
DIM = 1024


def pack(vectors: M3Vectors) -> tuple[bytes, bytes, bytes]:
    ids = np.fromiter(vectors.sparse.keys(), dtype=np.int32, count=len(vectors.sparse))
    weights = np.fromiter(vectors.sparse.values(), dtype=np.float32, count=len(vectors.sparse))
    return np.ascontiguousarray(vectors.colbert, dtype=np.float16).tobytes(), ids.tobytes(), weights.tobytes()


def unpack(dense: list[float] | np.ndarray, colbert: bytes, ids: bytes, weights: bytes) -> M3Vectors:
    sparse = dict(zip(np.frombuffer(ids, dtype=np.int32).tolist(), np.frombuffer(weights, dtype=np.float32).tolist()))
    return M3Vectors(list(dense), sparse, np.frombuffer(colbert, dtype=np.float16).reshape(-1, DIM))


def store(conn: sqlite3.Connection, chunk_id: int, packed: tuple[bytes, bytes, bytes]) -> None:
    conn.execute("INSERT OR REPLACE INTO chunk_m3 VALUES (?, ?, ?, ?)", (chunk_id, *packed))


def scores(query: M3Vectors, passage: M3Vectors) -> dict[str, float]:
    dense = float(np.dot(np.asarray(query.dense, dtype=np.float32), np.asarray(passage.dense, dtype=np.float32)))
    sparse = sum(weight * passage.sparse.get(token, 0.0) for token, weight in query.sparse.items())
    q = query.colbert.astype(np.float32)
    p = passage.colbert.astype(np.float32)
    colbert = float((q @ p.T).max(axis=1).sum() / len(q)) if len(q) and len(p) else 0.0
    combined = sum(WEIGHTS[name] * value for name, value in
                   (("dense", dense), ("sparse", sparse), ("colbert", colbert))) / sum(WEIGHTS.values())
    return {"dense": dense, "sparse": sparse, "colbert": colbert, "combined": combined}


def backfill(conn: sqlite3.Connection, embedder: Embedder, batch: int = 32, progress=None) -> int:
    """Compute and store vectors for chunks that have none (an index built before R10)."""
    done = 0
    while True:
        rows = conn.execute(
            """SELECT c.id, c.text FROM chunks c LEFT JOIN chunk_m3 m ON m.chunk_id = c.id
               WHERE m.chunk_id IS NULL ORDER BY c.id LIMIT ?""", (batch,)).fetchall()
        if not rows:
            return done
        encoded = embedder.encode([text for _, text in rows])
        if encoded is None:
            raise RuntimeError("This embedder cannot compute bge-m3 vectors.")
        with conn:
            for (chunk_id, text), vectors in zip(rows, encoded):
                # The chunk may have been deleted (and its id reused) while encoding:
                # only store if it still holds the text that was encoded.
                done += conn.execute(
                    """INSERT INTO chunk_m3 SELECT ?, ?, ?, ? WHERE EXISTS
                         (SELECT 1 FROM chunks WHERE id = ? AND text = ?)
                       AND NOT EXISTS (SELECT 1 FROM chunk_m3 WHERE chunk_id = ?)""",
                    (chunk_id, *pack(vectors), chunk_id, text, chunk_id)).rowcount
        if progress:
            progress(done)


def load(conn: sqlite3.Connection, embedder: Embedder, hits: list[Hit]) -> tuple[dict[int, M3Vectors], int]:
    """Stored vectors for the hits; missing ones (old index) are computed now and not stored.

    Returns the vectors and how many had to be computed."""
    ids = [hit.chunk_id for hit in hits]
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"""SELECT m.chunk_id, v.embedding, m.colbert, m.sparse_ids, m.sparse_weights
            FROM chunk_m3 m JOIN chunks_vec v ON v.chunk_id = m.chunk_id WHERE m.chunk_id IN ({marks})""", ids,
    ).fetchall() if ids else []
    found = {row[0]: unpack(np.frombuffer(row[1], dtype=np.float32), *row[2:]) for row in rows}
    missing = [hit for hit in hits if hit.chunk_id not in found]
    if missing:
        encoded = embedder.encode([hit.text for hit in missing])
        if encoded is None:
            raise RuntimeError("bge-m3 vectors are missing and this embedder cannot compute them.")
        found.update({hit.chunk_id: vectors for hit, vectors in zip(missing, encoded)})
    return found, len(missing)


def rerank(conn: sqlite3.Connection, embedder: Embedder, query: str, hits: list[Hit]) -> tuple[list[Hit], int]:
    """Hits by combined bge-m3 score (ties keep the incoming order), rerank_rank set.

    Returns the ranked hits and the number of passages encoded on the fly."""
    if not hits:
        return [], 0
    encoded = embedder.encode([query])
    if encoded is None:
        raise RuntimeError("The embedder has no bge-m3 heads.")
    vectors, computed = load(conn, embedder, hits)
    combined = [scores(encoded[0], vectors[hit.chunk_id])["combined"] for hit in hits]
    order = sorted(range(len(hits)), key=lambda i: (-combined[i], i))
    return [replace(hits[i], rerank_rank=rank, rerank_score=None) for rank, i in enumerate(order, 1)], computed
