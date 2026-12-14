from threading import Event

import anthropic
import pytest

import rag.graph
from rag.config import Config
from rag.graph import feedback_prompt, retry_reasons, run_answer_graph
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

    def fake_retrieve(conn, config, embedder, question, client, mode, cancelled):
        calls["retrieve"].append(config.final_k)
        return hits(config.final_k), {"mode": mode, "english": "", "translate_ms": 0, "rerank_ms": 0,
                                      "usage": {"translate": {}, "rerank": {}}, "fallbacks": []}

    def fake_generate(client, conn, used, question, config, cancelled, *, history=(), feedback=""):
        calls["generate"].append({"hits": len(used), "feedback": feedback})
        yield {"type": "text", "data": {"delta": f"answer {len(calls['generate'])}", "turn": 1}}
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
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path, final_k=6)

    def run(**options):
        from dataclasses import replace
        cancelled = options.pop("cancelled", Event())
        return list(run_answer_graph(None, replace(config, **options), None, "질문", object(), cancelled))

    return run, calls, results, terminal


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
    assert first == {"hits": 6, "feedback": ""}
    assert second["hits"] == 10 and "근거 없음: claim 1" in second["feedback"]
    usage = events[-2]["data"]
    # still unsupported after the one allowed retry: kept, not tried a third time
    assert usage["attempts"] == 2 and len(usage["evaluations"]) == 2
    assert usage["stages"]["answer"]["input_tokens"] == 2000 and usage["elapsed"] == 4
    assert usage["time_to_first_token"] == 2  # the first attempt's
    assert calls["verify"] == ["answer 1", "answer 2"]


def test_low_completeness_also_retries_but_conflicts_do_not(pipeline):
    assert retry_reasons(evaluation("supported", completeness=2)) == ["빠진 내용: 설명"]
    assert retry_reasons(evaluation("sources_conflict", "knowledge_conflict")) == []
    assert retry_reasons({"status": "error", "message": "x"}) == []
    assert "- 근거 없음: a" in feedback_prompt(["근거 없음: a"])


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
