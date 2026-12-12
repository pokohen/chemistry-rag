"""Compare retrieval modes (basic / translate / rerank) without generating answers.

For each question the English rendering is made once and reused: "translate"
is the RRF top-k of the bilingual pool, "rerank" is the same pool reordered by
Claude. Only translation and rerank calls are billed.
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
from rag.retrieve import fuse, ranked_lists

MODES = ("basic", "translate", "rerank")
# USD per million tokens for Claude Sonnet 5.5: input, output, cache write, cache read.
PRICE = (2.0, 10.0, 2.5, 0.10)


def cost(usage: dict) -> float:
    return (usage.get("input_tokens", 0) * PRICE[0] + usage.get("output_tokens", 0) * PRICE[1]
            + usage.get("cache_creation_input_tokens", 0) * PRICE[2]
            + usage.get("cache_read_input_tokens", 0) * PRICE[3]) / 1e6


def evaluate_item(conn, config, embedder, client, item) -> dict:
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
    start = perf_counter()
    try:
        ranked, usage = rerank(client, question, english or question, pool, config.rerank_excerpt_tokens)
    except Exception as exc:  # recorded, not fatal: the RRF order stands in
        ranked, usage = pool, {}
        row["rerank_error"] = type(exc).__name__
    row.update(rerank_ms=round((perf_counter() - start) * 1000))
    row["usage"]["rerank"] = usage
    rows["rerank"] = rank_result(item, ranked[:config.final_k])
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
    }
    per_question = [cost(r["usage"].get("translate", {})) + cost(r["usage"].get("rerank", {})) for r in rows]
    out["cost_per_question"] = round(mean(per_question), 5)
    out["errors"] = {"translate": sum(1 for r in rows if "translate_error" in r),
                     "rerank": sum(1 for r in rows if "rerank_error" in r)}
    return out


def run(config_path: Path, golden_paths: list[Path], out: Path, limit: int | None = None) -> Path:
    config = Config.load(config_path)
    embedder = BgeM3Embedder(config.embed_model)
    directory = out / ("retrieval-" + datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S"))
    directory.mkdir(parents=True)
    report = {"model": MODEL, "index": str(config.db_path), "rerank_candidates": config.rerank_candidates,
              "final_k": config.final_k, "sets": {}}
    with claude_client() as client, closing(open_db(config.db_path, embedder.model, config.embed_dim)) as conn:
        for path in golden_paths:
            items = read_jsonl(path)[:limit]
            rows = []
            for item in items:
                rows.append(evaluate_item(conn, config, embedder, client, item))
                print(f"{item['id']}: " + " ".join(f"{m}={rows[-1]['results'][m]['rank']}" for m in MODES), flush=True)
            with (directory / f"{path.stem}.jsonl").open("w", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            report["sets"][path.stem] = summarize(rows)
    write_json(directory / "summary.json", report)
    return directory
