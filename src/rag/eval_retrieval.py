"""Compare retrieval modes without generating answers.

For each question the English rendering is made once and reused, and every
reranker reorders the same bilingual RRF pool:
  basic      Korean query only, RRF top-k
  translate  Korean + English queries, RRF top-k
  rerank     the pool reordered by Claude Sonnet
  bge        the pool reordered by bge-reranker-v2-m3 (Korean question)
  bge_en     the same with the English question
  cascade    bge (Korean question) keeps CASCADE_KEEP candidates, then Sonnet reorders those
  cascade_en the same with bge scoring the English question
Only translation and the Sonnet calls are billed; bge runs locally.
"""
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from time import perf_counter

from rag.config import Config
from rag.db import open_db
from rag.embed import BgeM3Embedder
from rag.evaluate import rank_result, read_jsonl, retrieval_summary, write_json
from rag.generate import claude_client
from rag.rerank import MODEL, needs_translation, rerank, translate
from rag.rerank_bge import MODEL as BGE_MODEL, BgeReranker
from rag.retrieve import fuse, ranked_lists

MODES = ("basic", "translate", "rerank", "bge", "bge_en", "cascade", "cascade_en")
CASCADE_KEEP = 10  # candidates bge passes on to Sonnet in the cascade
# USD per million tokens for Claude Sonnet 5.5: input, output, cache write, cache read.
PRICE = (2.0, 10.0, 2.5, 0.10)


def cost(usage: dict) -> float:
    return (usage.get("input_tokens", 0) * PRICE[0] + usage.get("output_tokens", 0) * PRICE[1]
            + usage.get("cache_creation_input_tokens", 0) * PRICE[2]
            + usage.get("cache_read_input_tokens", 0) * PRICE[3]) / 1e6


def sonnet(client, question, english, pool, config, row, key):
    start = perf_counter()
    try:
        ranked, usage = rerank(client, question, english or question, pool, config.rerank_excerpt_tokens)
    except Exception as exc:  # recorded, not fatal: the incoming order stands in
        ranked, usage = pool, {}
        row[f"{key}_error"] = type(exc).__name__
    row[f"{key}_ms"] = round((perf_counter() - start) * 1000)
    row["usage"][key] = usage
    return ranked


def evaluate_item(conn, config, embedder, client, item, bge: BgeReranker) -> dict:
    question = item["question"]
    start = perf_counter()
    korean = ranked_lists(conn, config, embedder, question)
    basic_ms = (perf_counter() - start) * 1000
    rows = {"basic": rank_result(item, fuse(conn, [korean], config.final_k))}
    row = {"id": item["id"], "basic_ms": round(basic_ms), "usage": {}, "english": ""}

    start = perf_counter()
    try:
        english, usage = translate(client, question) if needs_translation(question) else (question, {})
    except Exception as exc:  # same as the app: continue with the Korean query
        english, usage = "", getattr(exc, "usage", {})
        row["translate_error"] = type(exc).__name__
    row.update(english=english, translate_ms=round((perf_counter() - start) * 1000))
    row["usage"]["translate"] = usage
    lists = [korean] + ([ranked_lists(conn, config, embedder, english)] if english and english != question else [])
    rows["translate"] = rank_result(item, fuse(conn, lists, config.final_k))

    pool = fuse(conn, lists, max(config.rerank_candidates, config.final_k))
    rows["rerank"] = rank_result(item, sonnet(client, question, english, pool, config, row, "rerank")[:config.final_k])

    start = perf_counter()
    by_bge = bge.rerank(question, pool)
    row["bge_ms"] = round((perf_counter() - start) * 1000)
    rows["bge"] = rank_result(item, by_bge[:config.final_k])
    by_bge_en = bge.rerank(english or question, pool)
    rows["bge_en"] = rank_result(item, by_bge_en[:config.final_k])
    # what bge keeps for Sonnet: did the answer page survive the first cut?
    row["bge_keep_rank"] = next((i for i, hit in enumerate(by_bge[:CASCADE_KEEP], 1)
                                 if rank_result(item, [hit])["rank"] == 1), None)
    cascade = sonnet(client, question, english, by_bge[:CASCADE_KEEP], config, row, "cascade")
    rows["cascade"] = rank_result(item, cascade[:config.final_k])
    cascade_en = sonnet(client, question, english, by_bge_en[:CASCADE_KEEP], config, row, "cascade_en")
    rows["cascade_en"] = rank_result(item, cascade_en[:config.final_k])
    row["results"] = rows
    return row


def summarize(rows: list[dict]) -> dict:
    out = {}
    for mode in MODES:
        out[mode] = retrieval_summary([row["results"][mode] for row in rows])["metrics"]["overall"]
    p90 = lambda values: sorted(values)[max(0, int(len(values) * 0.9) - 1)] if values else 0
    out["time_ms"] = {
        "basic_mean": round(mean(r["basic_ms"] for r in rows)),
        "translate_mean": round(mean(r["translate_ms"] for r in rows)),
        "rerank_mean": round(mean(r["rerank_ms"] for r in rows)),
        "rerank_p90": p90([r["rerank_ms"] for r in rows]),
        "bge_mean": round(mean(r["bge_ms"] for r in rows)),
        "cascade_sonnet_mean": round(mean(r["cascade_ms"] for r in rows)),
    }
    translate_cost = [cost(r["usage"].get("translate", {})) for r in rows]
    out["cost_per_question"] = {
        "translate": round(mean(translate_cost), 5),
        "rerank": round(mean(cost(r["usage"].get("rerank", {})) for r in rows), 5),
        "cascade": round(mean(cost(r["usage"].get("cascade", {})) for r in rows), 5),
        "cascade_en": round(mean(cost(r["usage"].get("cascade_en", {})) for r in rows), 5),
    }
    answerable = [r for r in rows if r["results"]["basic"]["type"] != "unanswerable"]
    out["bge_keeps_answer_in_top10"] = (
        sum(r["bge_keep_rank"] is not None for r in answerable) / len(answerable) if answerable else None)
    out["errors"] = {key: sum(1 for r in rows if f"{key}_error" in r)
                     for key in ("translate", "rerank", "cascade", "cascade_en")}
    return out


def run(config_path: Path, golden_paths: list[Path], out: Path, limit: int | None = None) -> Path:
    config = Config.load(config_path)
    embedder = BgeM3Embedder(config.embed_model)
    bge = BgeReranker()
    directory = out / ("retrieval-" + datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S"))
    directory.mkdir(parents=True)
    report = {"model": MODEL, "bge_model": BGE_MODEL, "cascade_keep": CASCADE_KEEP, "index": str(config.db_path),
              "rerank_candidates": config.rerank_candidates, "final_k": config.final_k, "sets": {}}
    with claude_client() as client, closing(open_db(config.db_path, embedder.model, config.embed_dim)) as conn:
        for path in golden_paths:
            items = read_jsonl(path)[:limit]
            rows = []
            for item in items:
                rows.append(evaluate_item(conn, config, embedder, client, item, bge))
                print(f"{item['id']}: " + " ".join(f"{m}={rows[-1]['results'][m]['rank']}" for m in MODES), flush=True)
            with (directory / f"{path.stem}.jsonl").open("w", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            report["sets"][path.stem] = summarize(rows)
    write_json(directory / "summary.json", report)
    return directory
