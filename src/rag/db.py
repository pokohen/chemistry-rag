import sqlite3
import warnings
from pathlib import Path

import sqlite_vec


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY,
  source_path TEXT NOT NULL,
  source_type TEXT NOT NULL CHECK (source_type IN ('pdf','docx','code','db')),
  title TEXT,
  sha256 TEXT NOT NULL UNIQUE,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ord INTEGER NOT NULL,
  text TEXT NOT NULL,
  locator TEXT NOT NULL,
  token_count INTEGER
);
CREATE TABLE IF NOT EXISTS document_jobs (
  document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK (status IN ('indexing', 'error'))
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, content='chunks', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
  chunk_id INTEGER PRIMARY KEY,
  embedding FLOAT[1024]
);
CREATE TABLE IF NOT EXISTS page_images (
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page INTEGER NOT NULL,
  path TEXT NOT NULL,
  has_figures INTEGER NOT NULL,
  PRIMARY KEY (document_id, page)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
-- bge-m3 ColBERT (float16, tokens x 1024) and sparse (int32 ids, float32 weights) per chunk (R10)
CREATE TABLE IF NOT EXISTS chunk_m3 (
  chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
  colbert BLOB NOT NULL,
  sparse_ids BLOB NOT NULL,
  sparse_weights BLOB NOT NULL
);
"""


def open_db(path: Path, embed_model: str, embed_dim: int = 1024) -> sqlite3.Connection:
    if sqlite3.sqlite_version_info < (3, 34, 0):
        raise RuntimeError(f"FTS5 trigram requires SQLite >= 3.34 (found {sqlite3.sqlite_version}); use uv-managed Python.")
    if not hasattr(sqlite3.Connection, "enable_load_extension"):
        raise RuntimeError("sqlite-vec requires extension loading; use uv-managed Python.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # One request uses its connection from one step at a time, but the answer graph
    # (LangGraph) runs its steps on worker threads, so allow a hand-over between threads.
    conn = sqlite3.connect(path, timeout=60, check_same_thread=False)
    try:
        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            conn.enable_load_extension(False)
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.executescript(SCHEMA)
        except sqlite3.OperationalError as exc:
            raise RuntimeError(f"Could not initialize SQLite schema. FTS5 trigram and sqlite-vec are required: {exc}") from exc
        expected = {"embed_model": embed_model, "embed_dim": str(embed_dim), "schema_version": "1"}
        actual = dict(conn.execute("SELECT key, value FROM meta"))
        if expected.keys() - actual.keys():
            with conn:
                conn.executemany("INSERT OR IGNORE INTO meta VALUES (?, ?)", expected.items())
            actual = dict(conn.execute("SELECT key, value FROM meta"))
        # Start the document ID high-water mark from the current maximum (R02).
        with conn:
            conn.execute("""INSERT OR IGNORE INTO meta VALUES
                            ('document_id_hwm', (SELECT COALESCE(MAX(id), 0) FROM documents))""")
        for key in ("embed_model", "embed_dim"):
            if actual[key] != expected[key]:
                warnings.warn(f"Database {key} is {actual[key]}, configured {expected[key]}. Reindex to change embeddings.", stacklevel=2)
        return conn
    except BaseException:
        conn.close()
        raise


def allocate_document_id(conn: sqlite3.Connection) -> int:
    """Return a document ID that was never used before, even after deletions.

    SQLite reuses the largest rowid once that row is deleted, which would let an
    old page URL or citation open a different PDF. Call this inside the write
    transaction that inserts the document.
    """
    hwm = conn.execute("SELECT CAST(value AS INTEGER) FROM meta WHERE key = 'document_id_hwm'").fetchone()
    largest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM documents").fetchone()[0]
    doc_id = max(hwm[0] if hwm else 0, largest) + 1
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('document_id_hwm', ?)", (str(doc_id),))
    return doc_id
