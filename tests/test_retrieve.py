import json
from contextlib import closing
from pathlib import Path

import pytest
import sqlite_vec

from rag.config import Config
from rag.db import open_db
from rag.embed import FakeEmbedder
from rag.retrieve import fts_query, reciprocal_rank_fusion, retrieve


def test_fts_query_treats_operators_as_plain_terms_and_drops_short_words():
    assert fts_query('원자 수 "오비탈" OR NEAR(전자배치*)') == '"오비탈" OR "near" OR "전자배치"'
    assert fts_query("결합 각") == ""
    assert fts_query("1.11절 O₂") == '"1.11"'


def test_rrf_uses_one_based_ranks():
    assert reciprocal_rank_fusion([1, 2], [3, 2]) == pytest.approx({
        1: 1 / 61, 2: 2 / 62, 3: 1 / 61,
    })


def test_hybrid_search_with_fake_embeddings(tmp_path):
    embedder = FakeEmbedder()
    config = Config.load(Path("config.yaml"))
    with closing(open_db(tmp_path / "rag.db", embedder.model)) as conn:
        conn.execute("INSERT INTO documents VALUES (1, 'book.pdf', 'pdf', 'Book', 'hash', NULL)")
        for idx, phrase in enumerate(("오비탈 설명", "오비탈 관련 내용", "벡터 전용"), 1):
            conn.execute("INSERT INTO chunks VALUES (?, 1, ?, ?, ?, 3)", (
                idx, idx, phrase, json.dumps({"page": idx}),
            ))
            conn.execute("INSERT INTO chunks_vec VALUES (?, ?)", (
                idx, sqlite_vec.serialize_float32(embedder.embed([phrase])[0]),
            ))
        hits = retrieve(conn, config, embedder, "오비탈 설명")
        assert hits[0].chunk_id == 1
        assert hits[0].filename == "book.pdf"
        assert hits[0].locator == {"page": 1}
        assert hits[0].bm25_rank == hits[0].vec_rank == 1
        assert hits[0].rrf == pytest.approx(2 / 61)
        assert next(hit for hit in hits if hit.chunk_id == 3).bm25_rank is None

        translated = retrieve(conn, config, embedder, "수", "오비탈")
        assert {hit.chunk_id for hit in translated if hit.bm25_rank} == {1, 2}


def test_display_name_uses_the_pdf_title_only_for_generic_file_names():
    from rag.retrieve import display_name

    assert display_name("Full.pdf", "Environmental Chemistry") == "Environmental Chemistry"
    assert display_name("full (1).pdf", "Organic Chemistry I") == "Organic Chemistry I"
    assert display_name("유기화학_1장_구조와결합.pdf", "유기화학_1장_구조와결합") == "유기화학 1장 구조와결합"
    assert display_name("LibreTexts_OrgChemI_ch1.pdf", "1: Structure and Bonding") == "LibreTexts OrgChemI ch1"
    assert display_name("Full.pdf", "") == "Full"


def test_display_name_edge_cases():
    from rag.retrieve import display_name

    assert display_name(" Full.pdf", "Organic Chemistry I") == "Organic Chemistry I"
    assert display_name("12345.pdf", "Environmental Chemistry") == "Environmental Chemistry"
    assert display_name("Full.pdf", "Full.pdf") == "Full"  # metadata repeats the file name
