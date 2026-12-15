import re
from contextlib import closing
from dataclasses import replace

import numpy as np
import pymupdf
import pytest

from rag.config import Config
from rag.db import open_db
from rag.embed import FakeEmbedder, M3Vectors
from rag.ingest import ingest_pdf
from rag.rerank import Ranking, Score, Translation, bilingual_retrieve
from rag.rerank_m3 import DIM, backfill, pack, rerank, scores, unpack
from rag.retrieve import Hit


class FakeClient:
    """Answers translate/rerank parse calls from queued results."""

    def __init__(self, *results):
        from types import SimpleNamespace
        self.results, self.calls = list(results), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self.parse))

    def with_options(self, **_):
        return self

    def parse(self, **kwargs):
        from types import SimpleNamespace
        self.calls.append(kwargs)
        usage = SimpleNamespace(input_tokens=10, output_tokens=2, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=self.results.pop(0), usage=usage)


def unit(seed: int) -> np.ndarray:
    vector = np.random.default_rng(seed).standard_normal(DIM).astype(np.float32)
    return vector / np.linalg.norm(vector)


class FakeM3(FakeEmbedder):
    """Words become ColBERT token vectors and sparse ids, so shared words score higher."""

    def __init__(self):
        self.encoded: list[str] = []

    def encode(self, texts):
        self.encoded.extend(texts)
        out = []
        for text, dense in zip(texts, self.embed(texts)):
            words = re.findall(r"\w+", text.lower()) or ["empty"]
            ids = [sum(map(ord, word)) % 997 for word in words]
            out.append(M3Vectors(dense, {i: 1.0 for i in ids}, np.stack([unit(i) for i in ids]).astype(np.float16)))
        return out


def test_pack_round_trip_and_score_math():
    q = M3Vectors([1.0] + [0.0] * (DIM - 1), {5: 0.5, 7: 2.0}, np.stack([unit(1), unit(2)]).astype(np.float16))
    p = M3Vectors([0.5] + [0.0] * (DIM - 1), {7: 0.25, 9: 1.0}, np.stack([unit(2), unit(3), unit(1)]).astype(np.float16))
    restored = unpack(np.asarray(p.dense, dtype=np.float32), *pack(p))
    assert restored.sparse == p.sparse and np.array_equal(restored.colbert, p.colbert)
    s = scores(q, restored)
    assert s["dense"] == pytest.approx(0.5)
    assert s["sparse"] == pytest.approx(0.5)              # only token 7 is shared: 2.0 x 0.25
    assert s["colbert"] == pytest.approx(1.0, abs=1e-3)   # each query token has an exact match
    assert s["combined"] == pytest.approx(0.4 * 0.5 + 0.2 * 0.5 + 0.4 * s["colbert"])


@pytest.fixture
def index(tmp_path):
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path, final_k=2, rerank_candidates=3,
                    reranker="m3", m3_keep=2)
    for name, text in (("a.pdf", "acid rain forms from sulfur dioxide"),
                       ("b.pdf", "methane has a tetrahedral bond angle"),
                       ("c.pdf", "benzene is aromatic")):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), text)
            pdf.save(tmp_path / name)
    embedder = FakeM3()
    with closing(open_db(config.db_path, "fake")) as conn:
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            ingest_pdf(tmp_path / name, conn, config, embedder)
    return config


def test_ingest_stores_vectors_and_deleting_a_document_removes_them(index):
    with closing(open_db(index.db_path, "fake")) as conn:
        assert conn.execute("SELECT count(*) FROM chunk_m3").fetchone()[0] == 3
        conn.execute("DELETE FROM documents WHERE id = (SELECT min(id) FROM documents)")
        conn.commit()
        assert conn.execute("SELECT count(*) FROM chunk_m3").fetchone()[0] == 2


def test_plain_embedders_store_no_vectors(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "plain text")
        pdf.save(tmp_path / "p.pdf")
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path)
    with closing(open_db(config.db_path, "fake")) as conn:
        ingest_pdf(tmp_path / "p.pdf", conn, config, FakeEmbedder())
        assert conn.execute("SELECT count(*) FROM chunk_m3").fetchone()[0] == 0


def test_rerank_orders_by_shared_words_and_computes_missing_vectors(index):
    embedder = FakeM3()
    with closing(open_db(index.db_path, "fake")) as conn:
        rows = conn.execute("SELECT id, text FROM chunks ORDER BY id").fetchall()
        hits = [Hit(i, text, {"page": 1}, 1, "x.pdf", None, None, 0.0, rank) for rank, (i, text) in enumerate(rows, 1)]
        ranked, computed = rerank(conn, embedder, "methane bond angle", hits)
        assert "methane" in ranked[0].text and [h.rerank_rank for h in ranked] == [1, 2, 3] and computed == 0
        conn.execute("DELETE FROM chunk_m3 WHERE chunk_id = ?", (rows[1][0],))
        embedder.encoded.clear()
        ranked, computed = rerank(conn, embedder, "methane bond angle", hits)
        assert computed == 1 and "methane" in ranked[0].text
        assert embedder.encoded == ["methane bond angle", rows[1][1]]  # the query, then the missing chunk
        assert backfill(conn, embedder) == 1 and backfill(conn, embedder) == 0


def test_m3_reranker_needs_no_rerank_call(index):
    client = FakeClient(Translation(english="methane bond angle"))
    with closing(open_db(index.db_path, "fake")) as conn:
        hits, report = bilingual_retrieve(conn, index, FakeM3(), "메테인 결합각", client, "rerank")
    assert len(client.calls) == 1 and report["reranker"] == "m3" and report["fallbacks"] == []
    assert "methane" in hits[0].text and len(hits) == 2 and report["usage"]["rerank"] == {}


def test_m3_then_sonnet_sends_only_the_kept_candidates(index):
    config = replace(index, reranker="m3_sonnet", m3_keep=2)
    client = FakeClient(Translation(english="methane bond angle"), Ranking(scores=[Score(id=1, score=1), Score(id=2, score=3)]))
    with closing(open_db(index.db_path, "fake")) as conn:
        hits, report = bilingual_retrieve(conn, config, FakeM3(), "메테인 결합각", client, "rerank")
    prompt = client.calls[1]["messages"][0]["content"]
    assert prompt.count("<candidate ") == 2
    assert [h.rerank_score for h in hits] == [3, 1] and report["fallbacks"] == []


def test_m3_failure_falls_back(index):
    class Broken(FakeEmbedder):
        def encode(self, texts):
            raise RuntimeError("no heads")
    client = FakeClient(Translation(english="methane bond angle"))
    with closing(open_db(index.db_path, "fake")) as conn:
        hits, report = bilingual_retrieve(conn, index, Broken(), "메테인 결합각", client, "rerank")
        assert report["fallbacks"] == ["m3"] and len(hits) == 2 and all(h.rerank_rank is None for h in hits)
        # m3_sonnet: Sonnet then scores the whole pool instead
        client = FakeClient(Translation(english="methane bond angle"),
                            Ranking(scores=[Score(id=1, score=1), Score(id=2, score=3), Score(id=3, score=0)]))
        hits, report = bilingual_retrieve(conn, replace(index, reranker="m3_sonnet"), Broken(), "메테인 결합각",
                                          client, "rerank")
    assert report["fallbacks"] == ["m3"] and client.calls[1]["messages"][0]["content"].count("<candidate ") == 3


@pytest.mark.parametrize("bad", ["reranker: claude", "m3_keep: 0", "m3_keep: 2.5", "m3_keep: true"])
def test_config_rejects_bad_reranker_values(tmp_path, bad):
    path = tmp_path / "config.yaml"
    path.write_text("chunk_size: 500\nchunk_overlap: 0.15\nrender_dpi: 72\nembed_model: fake\nembed_dim: 1024\n"
                    f"db_path: rag.db\n{bad}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        Config.load(path)


def test_ingest_without_heads_indexes_dense_only(tmp_path):
    from rag.embed import HeadsUnavailable
    from rag.ingest import encode_spooled

    class NoHeads(FakeEmbedder):
        def encode(self, texts):
            raise HeadsUnavailable("missing")
    vectors, spool = encode_spooled(NoHeads(), ["a", "b"])
    assert spool is None and vectors == FakeEmbedder().embed(["a", "b"])
    vectors, spool = encode_spooled(FakeM3(), [f"word{i}" for i in range(40)], batch=16)
    assert len(vectors) == 40 and len(spool.entries) == 40
    colbert, ids, weights = spool.read(37)
    assert np.frombuffer(colbert, dtype=np.float16).reshape(-1, DIM).shape[0] == 1
    spool.file.close()


def test_backfill_skips_a_chunk_replaced_while_encoding(index):
    with closing(open_db(index.db_path, "fake")) as conn:
        target = conn.execute("SELECT max(id) FROM chunks").fetchone()[0]
        conn.execute("DELETE FROM chunk_m3 WHERE chunk_id = ?", (target,))
        conn.commit()

        class Swapping(FakeM3):
            def encode(self, texts):
                out = super().encode(texts)
                if len(self.encoded) == len(texts):  # first batch only: another writer changes the chunk
                    conn.execute("UPDATE chunks SET text = 'replaced' WHERE id = ?", (target,))
                    conn.commit()
                return out
        embedder = Swapping()
        assert backfill(conn, embedder) == 1  # skipped once, then encoded again from the new text
        assert embedder.encoded[-1] == "replaced"
        ids = conn.execute("SELECT sparse_ids FROM chunk_m3 WHERE chunk_id = ?", (target,)).fetchone()[0]
        assert np.frombuffer(ids, dtype=np.int32).tolist() == [sum(map(ord, "replaced")) % 997]


def test_basic_only_evaluation_makes_no_claude_calls(index):
    from rag.eval_retrieval import evaluate_item

    class NoCalls:
        def __getattr__(self, name):
            raise AssertionError("Claude was called")
    item = {"id": "t", "type": "text", "question": "메테인 결합각", "expected_sources": [{"file": "b.pdf", "page": 1}]}
    with closing(open_db(index.db_path, "fake")) as conn:
        row = evaluate_item(conn, index, FakeM3(), NoCalls(), item, ("basic",))
    assert set(row["results"]) == {"basic"} and "translate_ms" not in row
