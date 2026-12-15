import hashlib
import json
import logging
import shutil
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import pymupdf
import sqlite_vec

from rag.chunking import chunk_pages
from rag.cleanup import clean_pages
from rag.config import Config
from rag.embed import Embedder, HeadsUnavailable
from rag.rerank_m3 import pack as pack_m3, store as store_m3
from rag.db import allocate_document_id
from rag.loaders.pdf import Section, extract_pages, footer_sections, is_book_matter, render_page, resolve_pdf_path


LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestResult:
    status: str
    pages: int = 0
    chunks: int = 0
    scrambled: tuple[int, ...] = ()
    embed_seconds: float = 0.0


class M3Spool:
    """bge-m3 ColBERT rows for one document, kept in a temporary file (R10).

    A large book has thousands of chunks of ~1 MB each: holding them in memory
    until the index transaction would not fit the server, so they are written
    out per batch and read back one chunk at a time while inserting."""

    def __init__(self):
        self.file = tempfile.TemporaryFile()
        self.entries: list[tuple[int, int, bytes, bytes]] = []

    def add(self, packed: tuple[bytes, bytes, bytes]) -> None:
        colbert, ids, weights = packed
        self.entries.append((self.file.tell(), len(colbert), ids, weights))
        self.file.write(colbert)

    def read(self, index: int) -> tuple[bytes, bytes, bytes]:
        offset, length, ids, weights = self.entries[index]
        self.file.seek(offset)
        data = self.file.read(length)
        self.file.seek(0, 2)
        return data, ids, weights


def encode_spooled(embedder: Embedder, texts: list[str], batch: int = 16) -> tuple[list[list[float]], M3Spool | None]:
    """Dense vectors, plus bge-m3 rerank vectors spooled to disk when the embedder has them."""
    vectors: list[list[float]] = []
    spool = M3Spool()
    try:
        for start in range(0, len(texts), batch):
            encoded = embedder.encode(texts[start:start + batch])
            if encoded is None:
                raise HeadsUnavailable("no bge-m3 heads")
            for item in encoded:
                vectors.append(item.dense)
                spool.add(pack_m3(item))
        return vectors, spool
    except HeadsUnavailable:
        spool.file.close()
        return embedder.embed(texts), None


def _already_indexed(conn: sqlite3.Connection, digest: str) -> bool:
    return conn.execute("SELECT 1 FROM documents WHERE sha256 = ?", (digest,)).fetchone() is not None


def ingest_pdf(
    path: Path, conn: sqlite3.Connection, config: Config, embedder: Embedder,
    *, reserved_id: int | None = None,
) -> IngestResult:
    path = resolve_pdf_path(path)
    source_path = unicodedata.normalize("NFC", str(path.resolve()))
    if path.suffix.lower() != ".pdf":
        raise ValueError("M1 ingestion supports PDF files.")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if reserved_id is None and _already_indexed(conn, digest):
        return IngestResult("skipped (already indexed by SHA-256)")

    with pymupdf.open(path) as pdf:
        pages = extract_pages(pdf)
        for page in pages:
            if not page.text.strip():
                LOG.warning("%s page %d has no text layer. Skipping text extraction for that page.", path.name, page.number)
        if not any(page.text.strip() for page in pages):
            return IngestResult("skipped (no text layer)")
        cleaned, scrambled = clean_pages(pages)
        sections = {
            number: Section(section, f"{section} {title}" if section[0].isdigit() else title)
            for number, (section, title) in config.section_maps.get(Path(source_path).name, {}).items()
        }
        body = cleaned
        if not sections and (footers := footer_sections(pages)):
            # Footers give every page its section and mark where the book's
            # own pages (cover, contents, licensing, index) start and end.
            sections = footers
            body = [page for page in cleaned if page.number in footers]
        body = [page for page in body if not is_book_matter(page)]
        chunks = chunk_pages(body, config.chunk_size, config.chunk_overlap, sections)
        model = dict(conn.execute("SELECT key, value FROM meta"))
        if model["embed_model"] != embedder.model or model["embed_dim"] != str(embedder.dim):
            raise ValueError("The database uses a different embedding configuration. Reset and reindex to change embeddings.")
        if embedder.dim != 1024:
            raise ValueError("The chunks_vec schema requires 1024-dimensional embeddings.")
        start = perf_counter()
        texts = [chunk.text for chunk in chunks]
        vectors, spool = encode_spooled(embedder, texts)
        embed_seconds = perf_counter() - start
        if len(vectors) != len(chunks) or any(len(vector) != embedder.dim for vector in vectors):
            raise ValueError("Embedding count or dimension did not match the chunks.")

        # Serialize ID allocation and asset publication across concurrent writers.
        conn.execute("BEGIN IMMEDIATE")
        page_dir = debug_dir = None
        try:
            title = pdf.metadata.get("title") or Path(source_path).stem
            if reserved_id is None:
                if _already_indexed(conn, digest):
                    conn.rollback()
                    return IngestResult("skipped (already indexed by SHA-256)")
                doc_id = allocate_document_id(conn)
                conn.execute(
                    "INSERT INTO documents(id, source_path, source_type, title, sha256) VALUES (?, ?, 'pdf', ?, ?)",
                    (doc_id, source_path, title, digest),
                )
            else:
                doc_id = reserved_id
                changed = conn.execute(
                    "UPDATE documents SET title = ? WHERE id = ? AND sha256 = ?", (title, doc_id, digest)
                ).rowcount
                if changed != 1:
                    raise ValueError("Uploaded PDF reservation no longer matches.")
            page_dir = config.data_dir / "pages" / str(doc_id)
            debug_dir = config.data_dir / "debug" / str(doc_id)
            page_dir.mkdir(parents=True, exist_ok=True)
            debug_dir.mkdir(parents=True, exist_ok=True)
            for page, clean in zip(pages, cleaned):
                image = page_dir / f"{page.number}.png"
                render_page(pdf, page.number, image, config.render_dpi)
                conn.execute(
                    "INSERT INTO page_images VALUES (?, ?, ?, ?)",
                    (doc_id, page.number, str(image), page.has_figures),
                )
                (debug_dir / f"page-{page.number}.raw.txt").write_text(page.text, encoding="utf-8")
                (debug_dir / f"page-{page.number}.clean.txt").write_text(clean.text, encoding="utf-8")
            for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
                chunk_id = conn.execute(
                    "INSERT INTO chunks(document_id, ord, text, locator, token_count) VALUES (?, ?, ?, ?, ?)",
                    (doc_id, index, chunk.text, json.dumps(chunk.locator), chunk.token_count),
                ).lastrowid
                conn.execute("INSERT INTO chunks_vec VALUES (?, ?)", (chunk_id, sqlite_vec.serialize_float32(vector)))
                if spool is not None:
                    store_m3(conn, chunk_id, spool.read(index))
            if reserved_id is not None:
                conn.execute("DELETE FROM document_jobs WHERE document_id = ?", (doc_id,))
            conn.commit()
        except BaseException:
            try:
                if spool is not None:
                    spool.file.close()
                for directory in (page_dir, debug_dir):
                    if directory is not None and directory.exists():
                        shutil.rmtree(directory)
            finally:
                conn.rollback()
            raise
    if spool is not None:
        spool.file.close()
    return IngestResult("indexed", len(pages), len(chunks), tuple(scrambled), embed_seconds)
