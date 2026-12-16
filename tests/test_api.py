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
        ("usage", {"turns": 2, "settings": {"image_mode": "tool", "verify": True, "retrieval_mode": "translate", "k": 4}}),
        ("done", {}),
    ]

    def fake(conn, config, embedder, question, cancelled, **kwargs):
        assert config.image_mode == "tool" and config.final_k == 4
        assert config.retrieval_mode == "translate" and question == "산소?"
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


SAME = {"image_mode": "off", "verify": False, "retrieval_mode": "basic", "k": 6}


@pytest.mark.parametrize("settings,force,reused", [
    (SAME, False, True),                                # identical settings: reuse
    (None, False, False),                               # no settings recorded: never reuse
    ({**SAME, "image_mode": "tool"}, False, False),     # different image mode
    ({**SAME, "verify": True}, False, False),           # verification was off before, on now
    ({**SAME, "k": 8}, False, False),                   # different retrieval depth
    (SAME, True, False),                                # "다시 묻기" forces a new answer
])
def test_duplicate_skip_and_bypasses(tmp_path, monkeypatch, settings, force, reused):
    class FixedEmbedder(FakeEmbedder):
        def embed(self, texts):
            assert texts == ["current", "previous"]
            return [[1.0, 0.0], [0.95, (1 - 0.95**2)**0.5]]

    calls = []

    def answer(conn, config, embedder, question, cancelled, *, history, **kwargs):
        calls.append((question, history))
        yield {"type": "done", "data": {}}

    def unexpected_retrieval(*args, **kwargs):
        pytest.fail("Unexpected retrieval")

    monkeypatch.setattr("rag.api.answer_events", answer)
    monkeypatch.setattr("rag.graph.bilingual_retrieve", unexpected_retrieval)
    with TestClient(create_app(config_for(tmp_path), FixedEmbedder())) as client:
        response = client.post("/api/ask", json={
            "question": "current", "image_mode": "off", "verify": False, "retrieval_mode": "basic", "k": 6,
            "force": force,
            "history": [{"question": "skipped", "answer": ""},
                        {"question": "previous", "answer": "answer", "image_mode": "off", "settings": settings}],
        })
    frames = [frame.splitlines() for frame in response.text.strip().split("\n\n")]
    if reused:
        assert [kind for kind, _ in frames] == ["event: duplicate", "event: usage", "event: done"]
        assert json.loads(frames[0][1][6:]) == {"index": 1, "similarity": 0.95}
        usage = json.loads(frames[1][1][6:])
        assert usage["duplicate"] and all(value == 0 for key, value in usage.items() if "tokens" in key)
        assert usage["settings"] == SAME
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
                                   "embed_model": "fake", "budget_lock": False, "credentials": True,
                                   "defaults": {"image_mode": "auto", "verify": True, "retrieval_mode": "basic", "k": 6}}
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


def test_indexer_survives_a_failing_job_and_stops_with_the_app(tmp_path, monkeypatch):
    import sqlite3
    import threading

    import rag.api

    real_open = rag.api.open_db
    failures = {"left": 4}  # the job's own open plus all three failure-status attempts

    def flaky_open(*args, **kwargs):
        if threading.current_thread().name == "indexer" and failures["left"]:
            failures["left"] -= 1
            raise sqlite3.OperationalError("database is locked")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(rag.api, "open_db", flaky_open)
    monkeypatch.setattr(rag.api.time, "sleep", lambda _: None)
    app = create_app(config_for(tmp_path), FakeEmbedder())
    with TestClient(app) as client:
        first = client.post("/api/documents", files={"file": ("a.pdf", sample_pdf("first methane"))}).json()["id"]
        second = client.post("/api/documents", files={"file": ("b.pdf", sample_pdf("second ethane"))}).json()["id"]
        client.app.state.wait_for_indexing()
        status = {doc["id"]: doc["status"] for doc in client.get("/api/documents").json()}
        # The first job could not even record its failure, so it stays queued for
        # the next start; the worker kept going and finished the second one.
        assert status == {first: "indexing", second: "ready"}
    assert not [t for t in threading.enumerate() if t.name == "indexer" and t.is_alive()]

    with TestClient(app) as client:  # a second lifespan resumes the stuck job
        client.app.state.wait_for_indexing()
        assert {doc["id"]: doc["status"] for doc in client.get("/api/documents").json()} == {
            first: "ready", second: "ready"}
        assert len([t for t in threading.enumerate() if t.name == "indexer" and t.is_alive()]) == 1


def test_deleted_document_ids_are_never_reused(tmp_path):
    config = config_for(tmp_path)
    with TestClient(create_app(config, FakeEmbedder())) as client:
        old = client.post("/api/documents", files={"file": ("old.pdf", sample_pdf("old methane"))}).json()["id"]
        client.app.state.wait_for_indexing()
        assert client.get(f"/api/pages/{old}/1").status_code == 200
        assert client.delete(f"/api/documents/{old}").status_code == 200
        new = client.post("/api/documents", files={"file": ("new.pdf", sample_pdf("new ethane"))}).json()["id"]
        client.app.state.wait_for_indexing()
        assert new > old
        assert client.get(f"/api/pages/{old}/1").status_code == 404  # an old citation cannot open new.pdf
        assert client.get(f"/api/pages/{new}/1").status_code == 200
        assert client.delete(f"/api/documents/{new}").status_code == 200

    # The CLI ingest path shares the same counter.
    from rag.ingest import ingest_pdf
    pdf = tmp_path / "direct.pdf"
    pdf.write_bytes(sample_pdf("direct acetylene"))
    with closing(open_db(config.db_path, "fake")) as conn:
        ingest_pdf(pdf, conn, config, FakeEmbedder())
        assert conn.execute("SELECT MAX(id) FROM documents").fetchone()[0] == new + 1


def test_existing_database_starts_the_id_counter_at_its_largest_id(tmp_path):
    import sqlite3

    config = config_for(tmp_path)
    with closing(open_db(config.db_path, "fake")) as conn:
        conn.execute("INSERT INTO documents(id, source_path, source_type, sha256) VALUES (7, 'x', 'pdf', 'h')")
        conn.execute("DELETE FROM meta WHERE key = 'document_id_hwm'")  # a database from before R02
        conn.commit()
    with closing(open_db(config.db_path, "fake")) as conn:
        assert dict(conn.execute("SELECT * FROM meta"))["document_id_hwm"] == "7"
        conn.execute("DELETE FROM documents WHERE id = 7")
        from rag.db import allocate_document_id
        assert allocate_document_id(conn) == 8


def test_frontend_cache_headers(tmp_path):
    config = config_for(tmp_path)
    dist = config.data_dir.parent / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>app</title>")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    with TestClient(create_app(config, FakeEmbedder())) as client:
        assert client.get("/").headers["cache-control"] == "no-cache"
        assert client.get("/some/route").headers["cache-control"] == "no-cache"
        assert "immutable" in client.get("/assets/index-abc123.js").headers["cache-control"]


def test_old_settings_shape_is_context_but_never_a_duplicate(tmp_path, monkeypatch):
    calls = []

    def answer(conn, config, embedder, question, cancelled, *, history, **kwargs):
        calls.append(history)
        yield {"type": "done", "data": {}}

    monkeypatch.setattr("rag.api.answer_events", answer)
    with TestClient(create_app(config_for(tmp_path), FakeEmbedder())) as client:
        response = client.post("/api/ask", json={
            "question": "same", "history": [{"question": "same", "answer": "a",
                                              "settings": {"image_mode": "auto", "verify": True, "translate": False, "k": 6}}],
        })
    assert response.status_code == 200
    assert calls == [[("same", "a")]]  # answered again, with the old exchange as context


def test_answers_after_a_retrieval_fallback_are_not_offered_for_reuse(tmp_path, monkeypatch):
    def answer(conn, config, embedder, question, cancelled, **_):
        yield {"type": "usage", "data": {"turns": 1, "retrieval": {"fallbacks": ["rerank"]}}}
        yield {"type": "done", "data": {}}

    monkeypatch.setattr("rag.api.answer_events", answer)
    with TestClient(create_app(config_for(tmp_path), FakeEmbedder())) as client:
        frames = client.post("/api/ask", json={"question": "q"}).text.strip().split("\n\n")
    usage = json.loads(frames[0].splitlines()[1][6:])
    assert usage["settings"] is None


def ask_events(client, question="질문", **body):
    with client.stream("POST", "/api/ask", json={"question": question, **body}) as response:
        frames = response.read().decode().strip().split("\n\n")
    return [(frame.splitlines()[0].removeprefix("event: "), json.loads(frame.splitlines()[1].removeprefix("data: ")))
            for frame in frames]


def test_answers_are_logged_and_the_daily_budget_stops_new_ones(tmp_path, monkeypatch):
    from dataclasses import replace
    from rag import qalog

    def fake(conn, config, embedder, question, cancelled, *, ledger, **kwargs):
        # $0.6 of answer tokens: 100,000 input x $4 + 10,000 output x $20 per million
        ledger["stages"]["answer"] = {"input_tokens": 100_000, "output_tokens": 10_000}
        ledger["attempts"] = 2
        yield {"type": "hits", "data": [{"name": "Book", "filename": "b.pdf", "locator": {"page": 3}}]}
        yield {"type": "text", "data": {"delta": "첫 답", "turn": 1}}
        yield {"type": "attempt", "data": {"attempt": 2, "flagged": []}}
        yield {"type": "text", "data": {"delta": "고친 답", "turn": 1}}
        yield {"type": "usage", "data": {"turns": 1, "attempts": 2, "cost_usd": 0.6, "stages": {},
                                         "time_to_first_token": 1.5, "evaluations": [{"attempt": 1, "status": "error"}]}}
        yield {"type": "done", "data": {}}

    monkeypatch.setattr("rag.api.answer_events", fake)
    config = replace(config_for(tmp_path), daily_budget_usd=1.0)
    with TestClient(create_app(config, FakeEmbedder())) as client:
        assert ask_events(client)[-1][0] == "done"
        (item,) = client.get("/api/logs").json()["items"]
        assert item["status"] == "done" and item["attempts"] == 2 and item["cost_usd"] == 0.6
        detail = client.get(f"/api/logs/{item['id']}").json()
        assert detail["answer"] == "고친 답" and detail["retrieval"]["sources"] == [
            {"name": "Book", "page": 3, "section": None}]
        assert client.get("/api/logs/999").status_code == 404
        assert client.get(f"/api/logs?before={2**63}").status_code == 422
        assert detail["ttft"] is not None and detail["ttft"] < 1  # measured from the request
        ask_events(client)  # spends 1.2 of the 1.0 budget
        blocked = ask_events(client)
        assert blocked == [("error", {"message": "오늘 사용 한도($1)에 도달했어요. 내일 다시 질문해 주세요."})]
        log = client.get("/api/logs").json()
        assert [item["status"] for item in log["items"]] == ["budget", "done", "done"]
        assert log["budget"]["spent"] == pytest.approx(1.2) and log["budget"]["limit"] == 1.0
        assert client.get("/api/logs/summary").json()[0]["questions"] == 3
    assert qalog.day_cost(tmp_path / "logs.db") == pytest.approx(1.2)


def test_concurrent_questions_cannot_both_pass_a_nearly_spent_budget(tmp_path, monkeypatch):
    import threading
    from dataclasses import replace
    from rag import qalog

    qalog.record(tmp_path / "logs.db", {"question": "earlier", "status": "done", "cost_usd": 0.6})
    release = threading.Event()
    entered = threading.Event()

    def slow(conn, config, embedder, question, cancelled, *, ledger, **kwargs):
        entered.set()
        release.wait(5)
        yield {"type": "done", "data": {}}

    monkeypatch.setattr("rag.api.answer_events", slow)
    with TestClient(create_app(replace(config_for(tmp_path), daily_budget_usd=1.0), FakeEmbedder())) as client:
        first = {}
        thread = threading.Thread(target=lambda: first.update(events=ask_events(client, "첫 질문")))
        thread.start()
        assert entered.wait(5)
        second = ask_events(client, "둘째 질문")  # 0.6 spent + 0.5 held by the first >= 1.0
        release.set()
        thread.join(5)
    assert second[0][0] == "error" and "잠시 후" in second[0][1]["message"]
    assert first["events"][-1][0] == "done"


def test_config_rejects_bad_retry_and_budget_values(tmp_path):
    base = "chunk_size: 500\nchunk_overlap: 0.15\nrender_dpi: 72\nembed_model: fake\nembed_dim: 1024\ndb_path: rag.db\n"
    path = tmp_path / "config.yaml"
    for bad in ("max_retries: 1.5", "max_retries: '1'", "max_retries: 3", "daily_budget_usd: .nan",
                "daily_budget_usd: -1", "daily_budget_usd: lots"):
        path.write_text(base + bad + "\n", encoding="utf-8")
        with pytest.raises(ValueError):
            Config.load(path)
    path.write_text(base + "daily_budget_usd: '2.5'\nmax_retries: 0\n", encoding="utf-8")
    loaded = Config.load(path)
    assert loaded.daily_budget_usd == 2.5 and loaded.max_retries == 0
