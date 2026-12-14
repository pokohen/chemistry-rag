from threading import Event

import anthropic
import pytest

import rag.graph
from rag.config import Config
from rag.graph import MISSING_NOTE, new_ledger, retry_notes, run_answer_graph
from rag.retrieve import Hit

USAGE = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}


def hits(n):
    return [Hit(i, f"text {i}", {"page": i}, 1, "book.pdf", i, i, 0.1) for i in range(1, n + 1)]


def evaluation(*verdicts, completeness=5):
    claims = [{"text": f"claim {i}", "verdict": v, "reason": "", "sources": []} for i, v in enumerate(verdicts)]
    return {"status": "done", "overall": "ok" if set(verdicts) <= {"supported"} else "check", "claims": claims,
            "scores": {"relevance": 5, "completeness": completeness, "clarity": 4}, "comment": "설명",
            "groundedness": 1.0, "elapsed": 0.1, "usage": USAGE}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    calls = {"generate": [], "verify": [], "retrieve": []}
    results = []
    terminal = {}
    failures = {}  # attempt number -> exception raised after reporting usage

    def fake_retrieve(conn, config, embedder, question, client, mode, cancelled):
        calls["retrieve"].append(config.final_k)
        return hits(config.final_k), {"mode": mode, "english": "", "translate_ms": 0, "rerank_ms": 0,
                                      "usage": {"translate": {}, "rerank": {}}, "fallbacks": []}

    def fake_generate(client, conn, used, question, config, cancelled, *, history=(), review_notes=()):
        calls["generate"].append({"hits": len(used), "notes": list(review_notes)})
        yield {"type": "text", "data": {"delta": f"answer {len(calls['generate'])}", "turn": 1}}
        if len(calls["generate"]) in failures:  # like generate: report spent tokens, then raise
            yield {"type": "usage", "data": {**USAGE, "turns": 1, "viewed": [], "elapsed": 1,
                                             "time_to_first_token": 1}}
            raise failures[len(calls["generate"])]
        if terminal:
            yield {"type": "usage", "data": {**USAGE, "turns": 1, "viewed": [], "elapsed": 2,
                                             "time_to_first_token": 1}}
            yield terminal
            return
        yield {"type": "citations", "data": []}
        yield {"type": "_answer", "data": {"text": f"answer {len(calls['generate'])}", "messages": []}}
        yield {"type": "usage", "data": {**USAGE, "turns": 1, "viewed": [], "elapsed": 2,
                                         "time_to_first_token": 1 + len(calls["generate"])}}
        yield {"type": "done", "data": {}}

    def fake_verify(client, question, answer, messages):
        calls["verify"].append(answer)
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(rag.graph, "bilingual_retrieve", fake_retrieve)
    monkeypatch.setattr(rag.graph, "generate", fake_generate)
    monkeypatch.setattr(rag.graph, "verify_answer", fake_verify)

    class Pipeline(tuple):
        pass
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path, final_k=6)

    def run(**options):
        from dataclasses import replace
        cancelled = options.pop("cancelled", Event())
        ledger = options.pop("ledger", None)
        return list(run_answer_graph(None, replace(config, **options), None, "질문", object(), cancelled,
                                     ledger=ledger))

    result = Pipeline((run, calls, results, terminal))
    result.failures = failures
    return result


def test_good_answer_is_evaluated_once(pipeline):
    run, calls, results, _ = pipeline
    results.append(evaluation("supported", "supported"))
    events = run()
    assert [e["type"] for e in events] == ["hits", "text", "citations", "verify", "verify", "usage", "done"]
    assert len(events[0]["data"]) == 6  # the retry extra stays hidden until a retry
    assert calls["retrieve"] == [10] and len(calls["generate"]) == 1
    assert events[4]["data"]["attempt"] == 1
    usage = events[-2]["data"]
    assert usage["attempts"] == 1 and usage["evaluations"][0]["overall"] == "ok"
    assert set(usage["stages"]) == {"answer", "verify"}
    assert usage["cost_usd"] == pytest.approx((1000 * 4 + 100 * 20 + 1000 * 2 + 100 * 10) / 1e6)


def test_unsupported_claim_answers_again_with_feedback_and_more_passages(pipeline):
    run, calls, results, _ = pipeline
    results.extend([evaluation("supported", "unsupported"), evaluation("unsupported")])
    events = run()
    kinds = [e["type"] for e in events]
    assert kinds == ["hits", "text", "citations", "verify", "verify", "attempt",
                     "hits", "text", "citations", "verify", "verify", "usage", "done"]
    attempt = events[5]["data"]
    assert attempt["attempt"] == 2 and attempt["flagged"] == [{"text": "claim 1", "verdict": "unsupported"}]
    assert len(events[6]["data"]) == 10
    first, second = calls["generate"]
    assert first == {"hits": 6, "notes": []}
    assert second == {"hits": 10, "notes": ["근거를 찾지 못한 주장: claim 1"]}
    usage = events[-2]["data"]
    # still unsupported after the one allowed retry: kept, not tried a third time
    assert usage["attempts"] == 2 and len(usage["evaluations"]) == 2
    assert usage["stages"]["answer"]["input_tokens"] == 2000 and usage["elapsed"] == 4
    assert usage["time_to_first_token"] == 2  # the first attempt's
    assert calls["verify"] == ["answer 1", "answer 2"]


def test_low_completeness_also_retries_but_conflicts_do_not(pipeline):
    # the evaluator's free-text comment never reaches the retry, only a fixed note
    assert retry_notes(evaluation("supported", completeness=2)) == [MISSING_NOTE]
    assert retry_notes(evaluation("sources_conflict", "knowledge_conflict")) == []
    assert retry_notes({"status": "error", "message": "x"}) == []


def test_two_retries_when_allowed(pipeline):
    run, calls, results, _ = pipeline
    results.extend([evaluation("unsupported")] * 3)
    events = run(max_retries=2)
    assert [e["data"]["attempt"] for e in events if e["type"] == "attempt"] == [2, 3]
    assert events[-2]["data"]["attempts"] == 3 and len(calls["generate"]) == 3


def test_api_failure_on_a_retry_keeps_what_was_spent(pipeline):
    run, calls, results, _ = pipeline
    pipeline.failures[2] = anthropic.APIConnectionError(request=None)
    results.append(evaluation("unsupported"))
    ledger = new_ledger()
    events = run(ledger=ledger)
    assert [e["type"] for e in events][-2:] == ["usage", "error"]
    assert events[-1]["data"] == {"message": "Claude에 연결할 수 없습니다."}
    usage = events[-2]["data"]
    assert usage["attempts"] == 2 and usage["partial"] is True
    assert usage["stages"]["answer"]["input_tokens"] == 2000  # both attempts' reported tokens
    assert ledger["stages"] == usage["stages"]


def test_cancel_during_evaluation_still_counts_the_calls(pipeline):
    run, calls, results, _ = pipeline
    cancelled = Event()
    ledger = new_ledger()

    def verify_then_cancel(*args):
        cancelled.set()
        return evaluation("supported")
    rag.graph.verify_answer = verify_then_cancel  # restored by monkeypatch teardown of the fixture
    events = run(cancelled=cancelled, ledger=ledger)
    assert "usage" not in [e["type"] for e in events]
    assert set(ledger["stages"]) == {"answer", "verify"} and ledger["attempts"] == 1


def test_no_retry_when_disabled_or_verification_off(pipeline):
    run, calls, results, _ = pipeline
    results.append(evaluation("unsupported"))
    events = run(max_retries=0)
    assert "attempt" not in [e["type"] for e in events] and calls["retrieve"] == [6]
    events = run(verify="off")
    assert [e["type"] for e in events] == ["hits", "text", "citations", "usage", "done"]
    assert events[-2]["data"]["evaluations"] == [] and len(calls["verify"]) == 1


def test_failed_verification_keeps_the_answer(pipeline):
    run, calls, results, _ = pipeline
    results.append(anthropic.APIConnectionError(request=None))
    events = run()
    assert events[4]["data"]["status"] == "error" and events[-1]["type"] == "done"
    assert events[-2]["data"]["evaluations"] == [{"attempt": 1, "status": "error"}]


def test_error_is_sent_after_usage_and_skips_evaluation(pipeline):
    run, calls, results, terminal = pipeline
    terminal.update(type="refusal", data={"message": "거절"})
    events = run()
    assert [e["type"] for e in events] == ["hits", "text", "usage", "refusal"]
    assert calls["verify"] == []


def test_cancelled_request_sends_no_usage(pipeline):
    run, calls, results, _ = pipeline
    cancelled = Event()
    cancelled.set()
    assert run(cancelled=cancelled) == []
