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
"""


def open_db(path: Path, embed_model: str, embed_dim: int = 1024) -> sqlite3.Connection:
    if sqlite3.sqlite_version_info < (3, 34, 0):
        raise RuntimeError(f"FTS5 trigram requires SQLite >= 3.34 (found {sqlite3.sqlite_version}); use uv-managed Python.")
    if not hasattr(sqlite3.Connection, "enable_load_extension"):
        raise RuntimeError("sqlite-vec requires extension loading; use uv-managed Python.")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=60)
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
        for key in ("embed_model", "embed_dim"):
            if actual[key] != expected[key]:
                warnings.warn(f"Database {key} is {actual[key]}, configured {expected[key]}. Reindex to change embeddings.", stacklevel=2)
        return conn
    except BaseException:
        conn.close()
        raise
