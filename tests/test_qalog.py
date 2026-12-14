import json
from contextlib import closing
from datetime import datetime, timezone

from rag import qalog


def evaluation(attempt, overall="ok", completeness=4):
    return {"attempt": attempt, "status": "done", "overall": overall, "groundedness": 1.0 if overall == "ok" else .5,
            "scores": {"relevance": 5, "completeness": completeness, "clarity": 4}, "comment": "c",
            "claims": 2, "flagged": []}


def test_days_follow_korean_time(tmp_path):
    path = tmp_path / "logs.db"
    late_utc = datetime(2026, 12, 14, 15, 30, tzinfo=timezone.utc)  # 00:30 on the 15th in Seoul
    qalog.record(path, {"question": "q", "status": "done", "cost_usd": 0.1}, now=late_utc)
    assert qalog.day_cost(path, "2026-12-15") == 0.1 and qalog.day_cost(path, "2026-12-14") == 0


def test_record_list_detail_and_summary(tmp_path):
    path = tmp_path / "logs.db"
    now = datetime(2026, 12, 14, 3, tzinfo=timezone.utc)
    first = qalog.record(path, {"question": "a", "answer": "A", "status": "done", "attempts": 2, "cost_usd": .2,
                                "elapsed": 10, "ttft": 3, "settings": {"k": 6},
                                "evaluations": [evaluation(1, "check", 2), evaluation(2)]}, now=now)
    qalog.record(path, {"question": "b", "status": "duplicate"}, now=now)
    qalog.record(path, {"question": "c", "status": "error", "message": "x", "cost_usd": .05}, now=now)
    items = qalog.list_entries(path)
    assert [item["question"] for item in items] == ["c", "b", "a"]
    assert items[2]["evaluation"]["attempt"] == 2 and "answer" not in items[2]
    assert qalog.list_entries(path, before=items[1]["id"])[0]["question"] == "a"
    detail = qalog.get_entry(path, first)
    assert detail["answer"] == "A" and detail["settings"] == {"k": 6} and len(detail["evaluations"]) == 2
    (day,) = qalog.summary(path, now=now)
    assert day["day"] == "2026-12-14" and day["questions"] == 3 and day["answered"] == 1
    assert day["reused"] == 1 and day["failed"] == 1 and day["retried"] == 1 and day["flagged"] == 0
    assert day["cost_usd"] == 0.25 and day["avg_scores"]["completeness"] == 4 and day["avg_elapsed"] == 10


def test_score_shown_only_for_the_kept_answer(tmp_path):
    path = tmp_path / "logs.db"
    failed_check = [evaluation(1, "check", 2), {"attempt": 2, "status": "error"}]
    qalog.record(path, {"question": "q", "status": "done", "attempts": 2, "evaluations": failed_check})
    (item,) = qalog.list_entries(path)
    assert item["evaluation"] is None
    assert qalog.summary(path)[0]["evaluated"] == 0


def test_partial_usage_is_marked(tmp_path):
    path = tmp_path / "logs.db"
    qalog.record(path, {"question": "q", "status": "cancelled", "cost_usd": .07, "partial": True})
    assert qalog.list_entries(path)[0]["partial"] == 1 and qalog.day_cost(path) == .07


def test_missing_log_file_reads_as_empty(tmp_path):
    path = tmp_path / "none.db"
    assert qalog.list_entries(path) == [] and qalog.summary(path) == [] and qalog.day_cost(path) == 0
    assert qalog.get_entry(path, 1) is None and not path.exists()
