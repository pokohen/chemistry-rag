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


# File names that say nothing about the book, e.g. LibreTexts downloads are all "Full.pdf".
GENERIC_NAME = re.compile(r"^(full|book|download|document|untitled|file|output)[\W_\d]*$", re.I)


def display_name(filename: str, title: str | None) -> str:
    """The name to show for a document: its file name, or the PDF title when the file name is generic."""
    stem = Path(filename.strip()).stem.strip()
    title = (title or "").strip()
    generic = GENERIC_NAME.match(stem) or stem.isdigit()
    useful_title = title and not GENERIC_NAME.match(Path(title).stem) and title not in {stem, filename.strip()}
    if generic and useful_title:
        return title
    return stem.replace("_", " ")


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
    # Set by bilingual retrieval / rerank (R4); None otherwise.
    rrf_rank: int | None = None
    rerank_score: int | None = None
    rerank_rank: int | None = None
    name: str = ""  # display name (see display_name)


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


def check_index(conn: sqlite3.Connection, embedder: Embedder) -> bool:
    """Raise if the index uses other embeddings; return False if it is empty."""
    model = dict(conn.execute("SELECT key, value FROM meta"))
    if model.get("embed_model") != embedder.model or model.get("embed_dim") != str(embedder.dim):
        raise ValueError("The database uses different embeddings. Reset and reindex before searching.")
    return conn.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is not None


def ranked_lists(conn: sqlite3.Connection, config: Config, embedder: Embedder,
                 query: str, extra_terms: str = "") -> tuple[list[int], list[int]]:
    """Keyword (BM25) and vector rankings of chunk ids for one query."""
    terms = fts_query(f"{query} {extra_terms}")
    lexical = [
        row[0] for row in conn.execute(
            """SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?
               ORDER BY bm25(chunks_fts), rowid LIMIT ?""",
            (terms, config.bm25_k),
        )
    ] if terms else []
    vector = sqlite_vec.serialize_float32(embedder.embed([query])[0])
    semantic = [
        row[0] for row in conn.execute(
            """SELECT chunk_id, distance FROM chunks_vec
               WHERE embedding MATCH ? AND k = ? ORDER BY distance""",
            (vector, config.vec_k),
        )
    ]
    return lexical, semantic


def fuse(conn: sqlite3.Connection, lists: list[tuple[list[int], list[int]]], limit: int) -> list[Hit]:
    """RRF over every keyword and vector list; ranks shown are the best per kind."""
    scores = reciprocal_rank_fusion(*(ranking for pair in lists for ranking in pair))

    def best(kind: int) -> dict[int, int]:
        ranks: dict[int, int] = {}
        for pair in lists:
            for rank, chunk_id in enumerate(pair[kind], 1):
                ranks[chunk_id] = min(rank, ranks.get(chunk_id, rank))
        return ranks

    bm25_ranks, vec_ranks = best(0), best(1)
    hits = []
    order = sorted(scores, key=lambda key: (-scores[key], key))[:limit]
    for position, chunk_id in enumerate(order, 1):
        chunk_text, locator, document_id, source, title = conn.execute(
            """SELECT c.text, c.locator, d.id, d.source_path, d.title FROM chunks AS c
               JOIN documents AS d ON d.id = c.document_id WHERE c.id = ?""",
            (chunk_id,),
        ).fetchone()
        filename = Path(source).name
        hits.append(Hit(chunk_id, chunk_text, json.loads(locator), document_id, filename,
                        bm25_ranks.get(chunk_id), vec_ranks.get(chunk_id), scores[chunk_id], position,
                        name=display_name(filename, title)))
    return hits


def retrieve(
    conn: sqlite3.Connection,
    config: Config,
    embedder: Embedder,
    question: str,
    english: str = "",
    limit: int | None = None,
) -> list[Hit]:
    """Hybrid retrieval; with `english`, the English rendering is searched too."""
    if min(config.bm25_k, config.vec_k, config.final_k) < 1:
        raise ValueError("Retrieval limits must be positive.")
    if not check_index(conn, embedder):
        return []
    lists = [ranked_lists(conn, config, embedder, question)]
    if english and english.strip() != question.strip():
        lists.append(ranked_lists(conn, config, embedder, english))
    return fuse(conn, lists, limit or config.final_k)
