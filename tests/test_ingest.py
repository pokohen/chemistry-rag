from contextlib import closing
from dataclasses import replace
from pathlib import Path

import sqlite3
import unicodedata

import pymupdf
import pytest

from rag.config import Config
from rag.db import open_db
from rag.embed import FakeEmbedder
from rag.ingest import ingest_pdf
from rag.loaders.pdf import resolve_pdf_path


SAMPLE = next(Path("samples/libretexts-ch1").glob("*.pdf"))


@pytest.fixture
def config(tmp_path):
    return replace(Config.load(), data_dir=tmp_path / "data", db_path=tmp_path / "rag.db", render_dpi=36)


def test_ingests_libretexts_with_fake_vectors_and_deduplicates(config):
    embedder = FakeEmbedder()
    with closing(open_db(config.db_path, embedder.model)) as conn:
        result = ingest_pdf(SAMPLE, conn, config, embedder)
        assert (result.status, result.pages) == ("indexed", 87)
        assert result.chunks > 0
        assert conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0] == result.chunks
        assert conn.execute("SELECT COUNT(*) FROM page_images").fetchone()[0] == 87
        assert len(list(config.data_dir.glob("pages/*/*.png"))) == 87
        sections = {row[0] for row in conn.execute("SELECT json_extract(locator, '$.section') FROM chunks")}
        assert {f"1.{index}" for index in range(1, 13)} <= sections
        assert ingest_pdf(SAMPLE, conn, config, embedder).status.startswith("skipped")
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def test_rolls_back_rows_and_files_after_vector_insert_fails(config, tmp_path):
    path = tmp_path / "mini.pdf"
    with pymupdf.open() as pdf:
        for number in range(3):
            pdf.new_page().insert_text((50, 60), f"1.{number} Section\nSample body text for section {number}.")
        pdf.save(path)
    embedder = FakeEmbedder()
    with closing(open_db(config.db_path, embedder.model)) as conn:
        conn.execute(
            """CREATE TRIGGER reject_second_chunk BEFORE INSERT ON chunks
               WHEN new.ord = 1 BEGIN SELECT RAISE(ABORT, 'forced chunk error'); END;"""
        )
        with pytest.raises(sqlite3.IntegrityError, match="forced chunk error"):
            ingest_pdf(path, conn, config, embedder)
        for table in ("documents", "chunks", "chunks_vec", "chunks_fts", "page_images"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert not list(config.data_dir.rglob("*.png"))
        assert not list(config.data_dir.rglob("*.txt"))
        conn.execute("DROP TRIGGER reject_second_chunk")
        assert ingest_pdf(path, conn, config, embedder).status == "indexed"


def test_ingests_nfd_filename_from_nfc_path(config, tmp_path, monkeypatch):
    filename = "유기화학_1장_구조와결합.pdf"
    nfc_path = tmp_path / filename
    nfd_path = tmp_path / unicodedata.normalize("NFD", filename)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 60), "A page with a text layer.")
        pdf.save(nfd_path)

    assert any(path.name == nfd_path.name for path in tmp_path.iterdir())
    # Exercise the fallback even on filesystems that resolve both spellings.
    original_exists = Path.exists

    def exists(path, *args, **kwargs):
        return path != nfc_path and original_exists(path, *args, **kwargs)

    monkeypatch.setattr(Path, "exists", exists)
    assert resolve_pdf_path(nfc_path) == nfd_path

    embedder = FakeEmbedder()
    with closing(open_db(config.db_path, embedder.model)) as conn:
        result = ingest_pdf(nfc_path, conn, config, embedder)
        assert (result.status, result.pages) == ("indexed", 1)
        stored = conn.execute("SELECT source_path FROM documents").fetchone()[0]
        assert stored == unicodedata.normalize("NFC", str(nfd_path.resolve()))
        assert ingest_pdf(nfd_path, conn, config, embedder).status.startswith("skipped")
