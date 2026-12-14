"""The answer pipeline as a LangGraph graph: retrieve, answer, evaluate, retry.

    retrieve -> answer -> evaluate --(problems found, retries left)--> retry -> answer
                  |          |
                  +----------+--> finish

The evaluate step is the answer check (rag.verify): it labels each claim against
the sources and scores the answer. When a claim has no support, or the answer
leaves out what the sources hold, the graph answers once more with that feedback
and with a few more retrieved passages. Every step streams its events to the
caller through LangGraph's custom stream, so the web app sees text as it is written.
"""
import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import asdict, replace
from threading import Event
from typing import TypedDict

import anthropic
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from rag.config import Config
from rag.embed import Embedder
from rag.generate import generate
from rag.pricing import USAGE_FIELDS, add_usage, stage_cost
from rag.rerank import bilingual_retrieve
from rag.verify import ERROR_MESSAGE, verify_answer

RETRY_EXTRA_HITS = 4  # a retry answers from this many more passages
LOW_SCORE = 2  # completeness at or below this asks for a retry


class AnswerState(TypedDict, total=False):
    attempt: int
    hits: list  # every retrieved hit (final_k + the retry extra)
    report: dict
    answer: str
    messages: list
    feedback: str
    usage: dict  # answer tokens summed over attempts
    stages: dict  # tokens per pipeline stage, for the cost
    turns: int
    viewed: list
    elapsed: float
    ttft: float | None
    evaluations: list  # one summary per evaluated attempt
    retry: bool
    terminal: dict | None  # error/refusal event, sent after the usage event
    cancelled: bool


def retry_reasons(evaluation: dict) -> list[str]:
    """Why an evaluated answer should be tried again (empty: keep it)."""
    if evaluation.get("status") != "done":
        return []
    reasons = [f"근거 없음: {claim['text']}" for claim in evaluation["claims"]
               if claim["verdict"] == "unsupported"]
    if evaluation["scores"]["completeness"] <= LOW_SCORE:
        reasons.append(f"빠진 내용: {evaluation['comment']}")
    return reasons


def feedback_prompt(reasons: list[str]) -> str:
    return (
        "\n\n이 질문에 대한 앞선 답변을 검토했더니 다음 문제가 있었습니다:\n"
        + "\n".join(f"- {reason}" for reason in reasons)
        + "\n이번에는 제공된 문서에서 근거를 찾을 수 있는 내용만 쓰고, 문서가 다루는 핵심 내용은 "
        "빠뜨리지 마세요. 근거를 찾을 수 없는 내용은 빼거나 문서에서 확인할 수 없다고 말하세요. "
        "앞선 답변이나 이 검토를 언급하지 말고 새 답변만 쓰세요."
    )


def evaluation_summary(attempt: int, evaluation: dict) -> dict:
    if evaluation.get("status") != "done":
        return {"attempt": attempt, "status": "error"}
    return {
        "attempt": attempt, "status": "done", "overall": evaluation["overall"],
        "groundedness": evaluation["groundedness"], "scores": evaluation["scores"],
        "comment": evaluation["comment"], "claims": len(evaluation["claims"]),
        "flagged": [{"text": claim["text"], "verdict": claim["verdict"]}
                    for claim in evaluation["claims"] if claim["verdict"] != "supported"],
    }


def build_graph(conn: sqlite3.Connection, config: Config, embedder: Embedder, question: str,
                client: anthropic.Anthropic, cancelled: Event, history: Sequence[tuple[str, str]]):
    evaluating = config.verify == "on"
    retries = config.max_retries if evaluating else 0
    extra = RETRY_EXTRA_HITS if retries else 0

    def retrieve(state: AnswerState):
        write = get_stream_writer()
        mode = config.retrieval_mode
        if mode != "basic":
            write({"type": "retrieval", "data": {"status": "running", "mode": mode}})
        if cancelled.is_set():
            return {"cancelled": True}
        wider = replace(config, final_k=config.final_k + extra)
        hits, report = bilingual_retrieve(conn, wider, embedder, question, client, mode, cancelled)
        if cancelled.is_set():
            return {"cancelled": True}
        if mode != "basic":
            write({"type": "retrieval", "data": {"status": "done", **report}})
        write({"type": "hits", "data": [asdict(hit) for hit in hits[:config.final_k]]})
        stages = {stage: add_usage({}, usage) for stage, usage in report["usage"].items() if usage}
        return {"hits": hits, "report": report, "stages": stages, "attempt": 0}

    def answer(state: AnswerState):
        write = get_stream_writer()
        attempt = state["attempt"] + 1
        hits = state["hits"] if attempt > 1 else state["hits"][:config.final_k]
        if attempt > 1:
            write({"type": "hits", "data": [asdict(hit) for hit in hits]})
        result: dict = {}
        usage = None
        terminal = None
        for event in generate(client, conn, hits, question, config, cancelled,
                              history=history, feedback=state.get("feedback", "")):
            kind = event["type"]
            if kind == "_answer":
                result = event["data"]
            elif kind == "usage":
                usage = event["data"]
            elif kind in {"error", "refusal"}:
                terminal = event
            elif kind != "done":
                write(event)
        update: dict = {"attempt": attempt, "terminal": terminal}
        if usage is None:  # cancelled before the answer finished
            return {**update, "cancelled": True}
        stages = dict(state.get("stages", {}))
        stages["answer"] = add_usage(dict(stages.get("answer", {})), usage)
        return {
            **update, "answer": result.get("text", ""), "messages": result.get("messages", []),
            "usage": add_usage(dict(state.get("usage", {})), usage), "stages": stages,
            "turns": state.get("turns", 0) + usage["turns"], "viewed": usage["viewed"],
            "elapsed": state.get("elapsed", 0) + usage["elapsed"],
            "ttft": state["ttft"] if "ttft" in state else usage["time_to_first_token"],
        }

    def evaluate(state: AnswerState):
        write = get_stream_writer()
        write({"type": "verify", "data": {"status": "running"}})
        if cancelled.is_set():
            return {"cancelled": True}
        try:
            evaluation = verify_answer(client, question, state["answer"], state["messages"])
        except (anthropic.APIError, ValueError):
            evaluation = {"status": "error", "message": ERROR_MESSAGE}
        if cancelled.is_set():
            return {"cancelled": True}
        attempt = state["attempt"]
        write({"type": "verify", "data": {**evaluation, "attempt": attempt}})
        stages = dict(state.get("stages", {}))
        stages["verify"] = add_usage(dict(stages.get("verify", {})), evaluation.get("usage"))
        reasons = retry_reasons(evaluation) if attempt <= retries else []
        return {
            "stages": stages, "retry": bool(reasons), "feedback": feedback_prompt(reasons) if reasons else "",
            "evaluations": [*state.get("evaluations", []), evaluation_summary(attempt, evaluation)],
        }

    def retry(state: AnswerState):
        write = get_stream_writer()
        last = state["evaluations"][-1]
        write({"type": "attempt", "data": {
            "attempt": state["attempt"] + 1,
            "flagged": last.get("flagged", []),
            "completeness": last.get("scores", {}).get("completeness"),
        }})
        return {}

    def finish(state: AnswerState):
        if state.get("cancelled") or cancelled.is_set():
            return {}
        write = get_stream_writer()
        stages = state.get("stages", {})
        usage = {key: state.get("usage", {}).get(key, 0) for key in USAGE_FIELDS}
        data = {
            **usage, "turns": state.get("turns", 0), "viewed": state.get("viewed", []),
            "elapsed": state.get("elapsed", 0), "time_to_first_token": state.get("ttft"),
            "attempts": state.get("attempt", 0), "stages": stages, "cost_usd": stage_cost(stages),
            "evaluations": state.get("evaluations", []),
        }
        if config.retrieval_mode != "basic" and "report" in state:
            data["retrieval"] = state["report"]
        write({"type": "usage", "data": data})
        write(state.get("terminal") or {"type": "done", "data": {}})
        return {}

    def after_retrieve(state: AnswerState):
        return "finish" if state.get("cancelled") else "answer"

    def after_answer(state: AnswerState):
        if state.get("cancelled") or state.get("terminal") or not evaluating:
            return "finish"
        return "evaluate"

    def after_evaluate(state: AnswerState):
        return "retry" if state.get("retry") and not state.get("cancelled") else "finish"

    graph = StateGraph(AnswerState)
    for name, node in (("retrieve", retrieve), ("answer", answer), ("evaluate", evaluate),
                       ("retry", retry), ("finish", finish)):
        graph.add_node(name, node)
    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges("retrieve", after_retrieve, ["answer", "finish"])
    graph.add_conditional_edges("answer", after_answer, ["evaluate", "finish"])
    graph.add_conditional_edges("evaluate", after_evaluate, ["retry", "finish"])
    graph.add_edge("retry", "answer")
    graph.add_edge("finish", END)
    return graph.compile()


def run_answer_graph(conn: sqlite3.Connection, config: Config, embedder: Embedder, question: str,
                     client: anthropic.Anthropic, cancelled: Event, *,
                     history: Sequence[tuple[str, str]] = ()) -> Iterator[dict]:
    graph = build_graph(conn, config, embedder, question, client, cancelled, history)
    for event in graph.stream({}, stream_mode="custom"):
        if cancelled.is_set():
            return
        yield event
