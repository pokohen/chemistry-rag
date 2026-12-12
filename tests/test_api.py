import hashlib
import json
from contextlib import closing

import pymupdf
import pytest
from fastapi.testclient import TestClient

from rag.api import AskBody, create_app, trim_history
from rag.config import Config
from rag.db import open_db
from rag.embed import FakeEmbedder


def config_for(tmp_path):
    return Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path)


def sample_pdf(text="A small test document about methane."):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        if text:
            page.insert_text((50, 70), text)
        return pdf.tobytes()


def test_sse_event_order_and_format(tmp_path, monkeypatch):
    expected = [
        ("hits", [{"rrf": 0.02}]), ("page_view", {"file": "book.pdf", "page": 73, "mode": "tool"}),
        ("text", {"delta": "두 개", "turn": 2}), ("citations", [{"number": 1}]),
        ("verify", {"status": "running"}),
        ("verify", {"status": "done", "overall": "ok", "claims": [], "usage": {}, "elapsed": 0.1}),
        ("usage", {"turns": 2}), ("done", {}),
    ]

    def fake(conn, config, embedder, question, cancelled):
        assert config.image_mode == "tool" and config.final_k == 4
        assert config.query_translate == "on" and question == "산소?"
        assert config.verify == "on"
        assert not cancelled.is_set()
        for kind, data in expected:
            yield {"type": kind, "data": data}

    monkeypatch.setattr("rag.api.answer_events", fake)
    with TestClient(create_app(config_for(tmp_path), FakeEmbedder())) as client:
        with client.stream("POST", "/api/ask", json={
            "question": " 산소? ", "k": 4, "image_mode": "tool", "translate": True, "verify": "on",
        }) as response:
            assert response.headers["content-type"].startswith("text/event-stream")
            frames = response.read().decode().strip().split("\n\n")
    assert [(kind.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
            for kind, data in (frame.splitlines() for frame in frames)] == expected


def test_history_limits_and_original_indices():
    body = AskBody(question="question", history=[
        {"question": "outside the last six", "answer": "old"},
        {"question": "empty", "answer": "  "},
        {"question": "refused", "answer": "partial", "status": "refusal"},
        {"question": "failed", "answer": "partial", "status": "error"},
        {"question": "sentence", "answer": "A complete sentence. " + "x" * 1300},
        {"question": "oversized", "answer": "x" * 1300},
        {"question": "q" * 8001, "answer": "most recent"},
    ])
    assert body.history[4].answer == "A complete sentence."
    assert len(body.history[5].answer) == 1200
    assert len(body.history[6].question) == 8000
    assert [index for index, _ in trim_history(body.history[:-1] + [
        body.history[-1].model_copy(update={"question": "new"}),
    ])] == [4, 5, 6]
    [(index, item)] = trim_history(body.history)
    assert index == 6 and len(item.answer) + len(item.question) == 8000


@pytest.mark.parametrize("mode,force,reused", [(None, False, True), ("off", False, True),
                                              ("tool", False, False), ("off", True, False)])
def test_duplicate_skip_and_bypasses(tmp_path, monkeypatch, mode, force, reused):
    class FixedEmbedder(FakeEmbedder):
        def embed(self, texts):
            assert texts == ["current", "previous"]
            return [[1.0, 0.0], [0.95, (1 - 0.95**2)**0.5]]

    calls = []

    def answer(conn, config, embedder, question, cancelled, *, history):
        calls.append((question, history))
        yield {"type": "done", "data": {}}

    def unexpected_retrieval(*args, **kwargs):
        pytest.fail("Unexpected retrieval")

    monkeypatch.setattr("rag.api.answer_events", answer)
    monkeypatch.setattr("rag.generate.retrieve", unexpected_retrieval)
    with TestClient(create_app(config_for(tmp_path), FixedEmbedder())) as client:
        response = client.post("/api/ask", json={
            "question": "current", "image_mode": "off", "force": force,
            "history": [{"question": "skipped", "answer": ""},
                        {"question": "previous", "answer": "answer", "image_mode": mode}],
        })
    frames = [frame.splitlines() for frame in response.text.strip().split("\n\n")]
    if reused:
        assert [kind for kind, _ in frames] == ["event: duplicate", "event: usage", "event: done"]
        assert json.loads(frames[0][1][6:]) == {"index": 1, "similarity": 0.95}
        usage = json.loads(frames[1][1][6:])
        assert usage["duplicate"] and all(value == 0 for key, value in usage.items() if "tokens" in key)
        assert not calls
    else:
        assert [kind for kind, _ in frames] == ["event: done"]
        assert calls == [("current", [("previous", "answer")])]


def test_upload_search_delete_and_page_safety(tmp_path):
    config = config_for(tmp_path)
    payload = sample_pdf()
    with TestClient(create_app(config, FakeEmbedder())) as client:
        response = client.post("/api/documents", files={"file": ("book.pdf", payload, "application/pdf")})
        assert response.status_code == 202
        doc_id = response.json()["id"]
        client.app.state.wait_for_indexing()
        [doc] = client.get("/api/documents").json()
        assert (doc["id"], doc["file"], doc["pages"], doc["chunks"], doc["status"]) == (
            doc_id, "book.pdf", 1, 1, "ready")
        assert client.post("/api/documents", files={"file": ("copy.pdf", payload)}).json()["id"] == doc_id
        assert len(client.get("/api/documents").json()) == 1
        assert client.get("/api/search", params={"q": "methane"}).json()[0]["document_id"] == doc_id
        page = client.get(f"/api/pages/{doc_id}/1")
        assert page.headers["content-type"] == "image/png"
        assert page.content.startswith(b"\x89PNG")
        for path in (f"/api/pages/{doc_id}/2", "/api/pages/99/1", "/api/pages/1/%2e%2e", "/api/pages/99999999999999999999/1"):
            assert client.get(path).status_code == 404

        assert client.delete(f"/api/documents/{doc_id}").status_code == 200
        assert client.get("/api/documents").json() == []
        assert client.get(f"/api/pages/{doc_id}/1").status_code == 404
        assert not list((tmp_path / "uploads").rglob("*.pdf"))
        for folder in ("pages", "debug"):
            assert not (tmp_path / folder / str(doc_id)).exists()
        with closing(open_db(config.db_path, "fake")) as conn:
            assert conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'methane'").fetchone()[0] == 0


def test_pdf_validation_and_failed_status(tmp_path):
    with TestClient(create_app(config_for(tmp_path), FakeEmbedder())) as client:
        assert client.post("/api/documents", files={"file": ("bad.pdf", b"not a PDF")}).status_code == 415
        assert client.post("/api/documents", files={"file": ("book.txt", sample_pdf())}).status_code == 415
        response = client.post("/api/documents", files={"file": ("empty.pdf", sample_pdf(""))})
        assert response.status_code == 202
        client.app.state.wait_for_indexing()
        assert client.get("/api/documents").json()[0]["status"] == "error"
        assert client.delete(f'/api/documents/{response.json()["id"]}').status_code == 200


def test_health_reports_only_credential_presence(tmp_path, monkeypatch):
    key = "test-only-credential"
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    with TestClient(create_app(config_for(tmp_path), FakeEmbedder())) as client:
        response = client.get("/api/health")
        assert response.json() == {"ok": True, "documents": 0, "chunks": 0,
                                   "embed_model": "fake", "credentials": True}
        assert key not in response.text
        assert "npm run build" in client.get("/").text


def test_restart_resumes_interrupted_indexing(tmp_path):
    config = config_for(tmp_path)
    path = tmp_path / "uploads" / "job" / "book.pdf"
    path.parent.mkdir(parents=True)
    payload = sample_pdf()
    path.write_bytes(payload)
    with closing(open_db(config.db_path, "fake")) as conn, conn:
        doc_id = conn.execute(
            "INSERT INTO documents(source_path, source_type, title, sha256) VALUES (?, 'pdf', 'book', ?)",
            (str(path), hashlib.sha256(payload).hexdigest())).lastrowid
        conn.execute("INSERT INTO document_jobs VALUES (?, 'indexing')", (doc_id,))
    with TestClient(create_app(config, FakeEmbedder())) as client:
        client.app.state.wait_for_indexing()
        [doc] = client.get("/api/documents").json()
        assert (doc["id"], doc["status"], doc["chunks"]) == (doc_id, "ready", 1)
