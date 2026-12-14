import json

import pytest

from rag.eval_report import export_report, verification_summary
from rag.evaluate import (
    ANSWER_MODEL, GOLDEN, JUDGE_MODEL, Grade, append_jsonl, pending_pairs,
    rank_result, read_jsonl, retrieval_summary, usage_cost, validate_judge,
)
from rag.retrieve import Hit


def hit(file, pages):
    return Hit(1, "", {"pages": pages}, 1, file, None, None, 0)


def test_retrieval_uses_file_and_inclusive_page_range():
    item = {"id": "t01", "type": "text", "expected_sources": [{"file": "lt.pdf", "page": 3}]}
    rows = [
        rank_result(item, [hit("note.pdf", [2, 3]), hit("lt.pdf", [2, 3])]),
        rank_result({**item, "id": "i01", "type": "image"}, [hit("lt.pdf", [4, 5])]),
        rank_result({"id": "u01", "type": "unanswerable", "expected_sources": []}, []),
    ]
    summary = retrieval_summary(rows)
    assert summary["metrics"]["overall"] == {
        "n": 2, "recall@1": 0, "recall@3": .5, "recall@6": .5, "mrr": .25,
    }
    assert summary["metrics"]["text"]["mrr"] == .5
    assert [row["id"] for row in summary["misses"]] == ["i01"]


def example_run(item_id, grade, verifier, mode="tool", kind="text"):
    return {
        "id": item_id, "type": kind, "mode": mode,
        "grade": {"verdict": grade, "reason": ""},
        "verification": {"overall": verifier, "claims": []},
        "pages": [{"file": "lt.pdf", "page": 3}],
        "total_time": 2, "ttft": 1,
        "usage": {"answer": {}, "verification": {}, "judge": {}},
    }


def test_verification_table():
    rows = [
        example_run("t01", "partial", "check"),
        example_run("t02", "incorrect", "ok"),
        example_run("t03", "correct", "check", mode="off"),
        example_run("u01", "correct", "ok", mode="off", kind="unanswerable"),
        example_run("u02", "incorrect", "check", mode="off", kind="unanswerable"),
        example_run("t04", "abstained", "ok"),
    ]
    result = verification_summary(rows, ["off", "tool"])
    assert result["tables"]["overall"] == {
        "tp": 1, "fn": 1, "fp": 1, "tn": 1, "excluded": 2,
        "problem_recall": .5, "specificity": .5,
    }
    assert result["tables"]["off"]["specificity"] == .5
    assert result["tables"]["tool"]["problem_recall"] == .5
    assert [row["id"] for row in result["disagreements"]] == ["t02", "t03"]


def test_resume_skips_persisted_pairs(tmp_path):
    path = tmp_path / "runs.jsonl"
    append_jsonl(path, {"id": "t01", "mode": "off", "error": "HTTP 429"})
    append_jsonl(path, {"id": "t02", "mode": "tool"})
    with path.open("ab") as stream:
        stream.write(b'{"id": "t02')
    first, second = {"id": "t01"}, {"id": "t02"}
    assert pending_pairs([first, second], ["off", "tool"], read_jsonl(path, repair_tail=True)) == [
        (first, "tool"), (second, "off"),
    ]


def test_cost_accounts_for_all_cache_rates():
    usage = dict.fromkeys(("input_tokens", "output_tokens", "cache_read_input_tokens",
                           "cache_creation_input_tokens"), 1_000_000)
    assert usage_cost(ANSWER_MODEL, usage) == pytest.approx(29.20)
    assert usage_cost(JUDGE_MODEL, usage) == pytest.approx(14.60)


def test_judge_validation_uses_six_golden_examples():
    outcomes = iter(["correct", "correct", "incorrect", "incorrect", "partial", "abstained"])
    records = []

    def fake_judge(item, answer):
        assert item["question"] and answer
        return Grade(verdict=next(outcomes), reason="검사용 결과입니다."), {}

    validate_judge(read_jsonl(GOLDEN), fake_judge, records.append)
    assert len(records) == 6
    assert all(record["grade"] == record["expected"] for record in records)
    with pytest.raises(ValueError, match="expected correct, got incorrect"):
        validate_judge(read_jsonl(GOLDEN), lambda *_: (Grade(verdict="incorrect", reason=""), {}),
                       records.append)


def test_report_from_runs_jsonl(tmp_path):
    item = {"id": "t01", "type": "text", "expected_sources": [{"file": "lt.pdf", "page": 3}]}
    retrieval = retrieval_summary([rank_result(item, [hit("lt.pdf", [3, 3])])])
    path = tmp_path / "runs.jsonl"
    append_jsonl(path, example_run("t01", "correct", "ok"))
    setup = {
        "work": {"modes": ["tool"], "config": {"final_k": 6}},
        "date": "2026-12-12", "commit": "abc",
        "index_stats": {"documents": 2, "chunks": 113, "page_images": 110},
    }
    export_report(tmp_path, setup, [item], retrieval, read_jsonl(path), .01, "완료")
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "| t01 | ✓ | lt.pdf p3 |" in report
    assert "Recall@6" in report and "## 결론" in report
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["matrix"]["t01"]["tool"] == "correct"
    assert summary["total_api_cost"] == .01


def test_evaluator_grades_the_final_attempt_and_prices_every_stage(tmp_path, monkeypatch):
    from contextlib import nullcontext
    import rag.evaluate as evaluate
    from rag.config import Config

    def events(*args, **kwargs):
        for attempt in (1, 2, 3):
            if attempt > 1:
                yield {"type": "attempt", "data": {"attempt": attempt, "flagged": []}}
            yield {"type": "citations", "data": [{"number": attempt}]}
            yield {"type": "text", "data": {"delta": f"answer {attempt}", "turn": 1}}
        stage = {"input_tokens": 1_000_000}
        yield {"type": "usage", "data": {
            "input_tokens": 1_000_000, "output_tokens": 0, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0, "turns": 3, "elapsed": 1,
            "stages": {"translate": stage, "rerank": stage, "answer": stage, "verify": stage}}}
        yield {"type": "done", "data": {}}

    graded = []
    monkeypatch.setattr(evaluate, "answer_events", events)
    monkeypatch.setattr(evaluate, "open_db", lambda *args: nullcontext())
    monkeypatch.setattr(evaluate, "closing", lambda value: value)
    monkeypatch.setattr(evaluate, "judge", lambda client, item, answer: (graded.append(answer), (None, {}))[1])
    vectors = type("V", (), {"model": "fake", "dim": 1024})()
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path)
    row = evaluate.evaluate_pair(None, config, vectors, {"id": "t1", "type": "text", "question": "q"}, "off")
    assert graded == ["answer 3"] and row["citations"] == [{"number": 3}] and row["attempts"] == 3
    # translate + rerank + verify at the judge's $2 input price, the answer at $4
    assert evaluate.row_cost(row) == pytest.approx(2 + 2 + 4 + 2)
