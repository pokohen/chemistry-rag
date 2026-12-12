from contextlib import closing

import pytest

from rag.db import open_db


def test_schema_and_fts_triggers(tmp_path):
    with closing(open_db(tmp_path / "rag.db", "fake")) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"documents", "chunks", "chunks_fts", "chunks_vec", "page_images", "meta"} <= tables
        assert dict(conn.execute("SELECT * FROM meta")) == {
            "embed_model": "fake", "embed_dim": "1024", "schema_version": "1", "document_id_hwm": "0",
        }
        doc = conn.execute("INSERT INTO documents(source_path, source_type, sha256) VALUES ('a', 'pdf', 'hash')").lastrowid
        chunk = conn.execute(
            "INSERT INTO chunks(document_id, ord, text, locator) VALUES (?, 0, '원자 오비탈의 예', '{}')", (doc,)
        ).lastrowid

        def search(term):
            return conn.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", (term,)).fetchall()

        assert search("오비탈") == [(chunk,)]
        conn.execute("UPDATE chunks SET text = '혼성화 설명' WHERE id = ?", (chunk,))
        assert search("오비탈") == []
        assert search("혼성화") == [(chunk,)]
        conn.execute("DELETE FROM documents WHERE id = ?", (doc,))
        assert search("혼성화") == []


def test_database_warns_on_model_and_dimension_change(tmp_path):
    path = tmp_path / "rag.db"
    open_db(path, "fake").close()
    with pytest.warns(UserWarning) as caught:
        open_db(path, "BAAI/bge-m3", 512).close()
    assert {str(warning.message).split()[1] for warning in caught} == {"embed_model", "embed_dim"}
