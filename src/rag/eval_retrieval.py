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
  m3         the pool reordered by bge-m3's own scores (English question, R10)
  m3_sonnet  bge-m3 keeps config.m3_keep candidates, then Sonnet reorders those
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
from rag.rerank_m3 import rerank as m3_rerank
from rag.retrieve import fuse, ranked_lists

MODES = ("basic", "translate", "rerank", "bge", "bge_en", "cascade", "cascade_en", "m3", "m3_sonnet")
DEFAULT_MODES = ("basic", "translate", "rerank", "m3", "m3_sonnet")
FREE = ("basic", "translate", "bge", "bge_en", "m3")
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


def kept(item, ranked, n) -> int | None:
    """Rank of the first expected page within the first n hits (did it survive a cut?)."""
    return next((i for i, hit in enumerate(ranked[:n], 1) if rank_result(item, [hit])["rank"] == 1), None)


def evaluate_item(conn, config, embedder, client, item, modes=DEFAULT_MODES, bge: BgeReranker | None = None) -> dict:
    question = item["question"]
    start = perf_counter()
    korean = ranked_lists(conn, config, embedder, question)
    basic_ms = (perf_counter() - start) * 1000
    rows = {"basic": rank_result(item, fuse(conn, [korean], config.final_k))}
    row = {"id": item["id"], "basic_ms": round(basic_ms), "usage": {}, "english": ""}

    if set(modes) <= {"basic"}:  # nothing else asked for: no Claude calls
        row["results"] = rows
        return row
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
    cut = max(config.m3_keep, config.final_k)  # what m3_sonnet actually sends to Sonnet
    row["rrf_keep_rank"] = kept(item, pool, cut)
    if "rerank" in modes:
        rows["rerank"] = rank_result(item, sonnet(client, question, english, pool, config, row, "rerank")[:config.final_k])
    if {"m3", "m3_sonnet"} & set(modes):
        start = perf_counter()
        by_m3, _ = m3_rerank(conn, embedder, english or question, pool)
        row["m3_ms"] = round((perf_counter() - start) * 1000)
        rows["m3"] = rank_result(item, by_m3[:config.final_k])
        row["m3_keep_rank"] = kept(item, by_m3, cut)
        if "m3_sonnet" in modes:
            ranked = sonnet(client, question, english, by_m3[:cut], config, row, "m3_sonnet")
            row["m3_sonnet_total_ms"] = row["m3_ms"] + row["m3_sonnet_ms"]  # local scoring + the Sonnet call
            rows["m3_sonnet"] = rank_result(item, ranked[:config.final_k])
    if bge is not None and {"bge", "bge_en", "cascade", "cascade_en"} & set(modes):
        start = perf_counter()
        by_bge = bge.rerank(question, pool)
        row["bge_ms"] = round((perf_counter() - start) * 1000)
        rows["bge"] = rank_result(item, by_bge[:config.final_k])
        by_bge_en = bge.rerank(english or question, pool)
        rows["bge_en"] = rank_result(item, by_bge_en[:config.final_k])
        row["bge_keep_rank"] = kept(item, by_bge, CASCADE_KEEP)
        if "cascade" in modes:
            cascade = sonnet(client, question, english, by_bge[:CASCADE_KEEP], config, row, "cascade")
            rows["cascade"] = rank_result(item, cascade[:config.final_k])
        if "cascade_en" in modes:
            cascade_en = sonnet(client, question, english, by_bge_en[:CASCADE_KEEP], config, row, "cascade_en")
            rows["cascade_en"] = rank_result(item, cascade_en[:config.final_k])
    row["results"] = rows
    return row


def summarize(rows: list[dict]) -> dict:
    out = {}
    for mode in MODES:
        if all(mode in row["results"] for row in rows):
            out[mode] = retrieval_summary([row["results"][mode] for row in rows])["metrics"]["overall"]
    p90 = lambda values: sorted(values)[max(0, int(len(values) * 0.9) - 1)] if values else 0
    timing = {"basic_mean": [r["basic_ms"] for r in rows]}
    if all("translate_ms" in r for r in rows):
        timing["translate_mean"] = [r["translate_ms"] for r in rows]
    for key in ("rerank", "m3", "m3_sonnet", "m3_sonnet_total", "bge", "cascade"):
        values = [r[f"{key}_ms"] for r in rows if f"{key}_ms" in r]
        if values:
            timing[f"{key}_mean"] = values
    out["time_ms"] = {key: round(mean(values)) for key, values in timing.items()}
    if "rerank_ms" in rows[0]:
        out["time_ms"]["rerank_p90"] = p90([r["rerank_ms"] for r in rows])
    out["cost_per_question"] = {key: round(mean(cost(r["usage"].get(key, {})) for r in rows), 5)
                                for key in ("translate", "rerank", "m3_sonnet", "cascade", "cascade_en")
                                if any(key in r["usage"] for r in rows)}
    answerable = [r for r in rows if r["results"]["basic"]["type"] != "unanswerable"]
    for key in ("rrf_keep_rank", "m3_keep_rank", "bge_keep_rank"):
        if answerable and all(key in r for r in answerable):
            out[key.replace("_rank", "")] = f"{sum(r[key] is not None for r in answerable)}/{len(answerable)}"
    out["errors"] = {key: sum(1 for r in rows if f"{key}_error" in r)
                     for key in ("translate", "rerank", "m3_sonnet", "cascade", "cascade_en")}
    return out


def run(config_path: Path, golden_paths: list[Path], out: Path, limit: int | None = None,
        modes: tuple[str, ...] = DEFAULT_MODES) -> Path:
    unknown = set(modes) - set(MODES)
    if not modes:
        raise ValueError("Choose at least one mode.")
    if unknown:
        raise ValueError(f"Unknown modes: {', '.join(sorted(unknown))}")
    config = Config.load(config_path)
    embedder = BgeM3Embedder(config.embed_model)
    bge = BgeReranker() if {"bge", "bge_en", "cascade", "cascade_en"} & set(modes) else None
    directory = out / ("retrieval-" + datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S"))
    directory.mkdir(parents=True)
    report = {"model": MODEL, "bge_model": BGE_MODEL, "cascade_keep": CASCADE_KEEP,
              "m3_cut": max(config.m3_keep, config.final_k),
              "modes": list(modes), "index": str(config.db_path),
              "rerank_candidates": config.rerank_candidates, "final_k": config.final_k, "sets": {}}
    with claude_client() as client, closing(open_db(config.db_path, embedder.model, config.embed_dim)) as conn:
        for path in golden_paths:
            items = read_jsonl(path)[:limit]
            rows = []
            for item in items:
                rows.append(evaluate_item(conn, config, embedder, client, item, modes, bge))
                print(f"{item['id']}: " + " ".join(f"{m}={r['rank']}" for m, r in rows[-1]["results"].items()), flush=True)
            with (directory / f"{path.stem}.jsonl").open("w", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            report["sets"][path.stem] = summarize(rows)
    write_json(directory / "summary.json", report)
    return directory
