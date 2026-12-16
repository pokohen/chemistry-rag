import hashlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from rag import qalog
from rag.api import create_app
from rag.lock import LOGIN_HASH_ENV, valid_hash
from test_api import FakeEmbedder, ask_events, config_for

LOGIN = ("boss", "correct horse")


def make_client(tmp_path, monkeypatch, login=True, budget=1.0):
    def fake(conn, config, embedder, question, cancelled, *, ledger, **kwargs):
        yield {"type": "done", "data": {}}

    monkeypatch.setattr("rag.api.answer_events", fake)
    # Set even when empty: load_dotenv must not bring in a real one.
    monkeypatch.setenv(LOGIN_HASH_ENV, hashlib.sha256(":".join(LOGIN).encode()).hexdigest() if login else "")
    return TestClient(create_app(replace(config_for(tmp_path), daily_budget_usd=budget), FakeEmbedder()))


def spend(tmp_path, usd, now=None):
    qalog.record(tmp_path / "logs.db", {"question": "q", "status": "done", "cost_usd": usd}, now=now)


def test_the_site_locks_when_the_budget_is_spent_and_the_admin_can_go_on(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        spend(tmp_path, 0.99)
        assert client.get("/api/documents").status_code == 200
        spend(tmp_path, 0.01)
        for path in ("/", "/assets/x.js", "/api/documents", "/api/logs", "/api/pages/1/1", "/docs"):
            answer = client.get(path)
            assert answer.status_code == 401 and answer.headers["www-authenticate"].startswith("Basic"), path
        assert "잠겨" in client.get("/").text and "잠갔" in client.get("/api/documents").json()["detail"]
        assert client.post("/api/ask", json={"question": "q"}).status_code == 401
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/documents", auth=("boss", "wrong")).status_code == 401
        for header in ("Basic", "Basic !!!", "Bearer abc", "Basic 7ZWc"):
            assert client.get("/api/documents", headers={"Authorization": header}).status_code == 401
        assert client.get("/api/documents", auth=LOGIN).status_code == 200
        client.auth = LOGIN
        assert ask_events(client)[-1][0] == "done"


def test_yesterdays_spending_does_not_lock_today(tmp_path, monkeypatch):
    spend(tmp_path, 5, now=datetime.now(timezone.utc) - timedelta(days=1))
    with make_client(tmp_path, monkeypatch) as client:
        assert client.get("/api/documents").status_code == 200


@pytest.mark.parametrize("login, budget", [(False, 1.0), (True, 0)])
def test_no_lock_without_a_login_or_a_limit(tmp_path, monkeypatch, login, budget):
    spend(tmp_path, 5)
    with make_client(tmp_path, monkeypatch, login, budget) as client:
        assert client.get("/api/documents").status_code == 200


def test_the_lock_opens_when_the_korean_day_changes(tmp_path, monkeypatch):
    with make_client(tmp_path, monkeypatch) as client:
        spend(tmp_path, 1)
        assert client.get("/api/documents").status_code == 401
        monkeypatch.setattr("rag.api.qalog.today", lambda now=None: "2999-01-01")
        assert client.get("/api/documents").status_code == 200


def test_an_unreadable_log_locks_and_an_unwritten_cost_still_counts(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("disk")

    with make_client(tmp_path, monkeypatch) as client:
        def costly(conn, config, embedder, question, cancelled, *, ledger, **kwargs):
            ledger["stages"]["answer"] = {"input_tokens": 300_000, "output_tokens": 0}  # $1.2
            yield {"type": "done", "data": {}}

        with monkeypatch.context() as patch:
            patch.setattr("rag.api.answer_events", costly)
            patch.setattr("rag.api.qalog.record", fail)
            assert ask_events(client)[-1][0] == "done"
        assert client.get("/api/documents").status_code == 401
    with make_client(tmp_path / "other", monkeypatch) as client:
        assert client.get("/api/health").json()["budget_lock"] is True
        monkeypatch.setattr("rag.api.qalog.day_cost", fail)
        assert client.get("/api/documents").status_code == 401
        assert client.get("/api/documents", auth=LOGIN).status_code == 200


def test_a_malformed_login_hash_is_an_error():
    assert valid_hash(None) is None and valid_hash(" ") is None
    with pytest.raises(ValueError):
        valid_hash("boss:password")
