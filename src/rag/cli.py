import argparse
import logging
import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import anthropic
import pymupdf
import yaml

from rag.config import Config
from rag.db import open_db
from rag.embed import BgeM3Embedder, FakeEmbedder
from rag.evaluate import evaluation_arguments, run_evaluation
from rag.generate import claude_client, answer_events, document_title
from rag.ingest import ingest_pdf
from rag.rerank import bilingual_retrieve
from rag.retrieve import Hit, retrieve
from rag.verify import VERDICT_LABELS


def section_sort(section: str) -> tuple:
    if all(part.isdecimal() for part in section.split(".")):
        return (0, tuple(map(int, section.split("."))))
    return (1, section)


def stats(conn: sqlite3.Connection, config: Config) -> None:
    totals = [0, 0, 0]
    documents = conn.execute("SELECT id, title, source_path FROM documents ORDER BY id").fetchall()
    for doc_id, title, path in documents:
        pages, figures = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(has_figures), 0) FROM page_images WHERE document_id = ?", (doc_id,)
        ).fetchone()
        counts = conn.execute(
            """SELECT json_extract(locator, '$.section'), COUNT(*)
               FROM chunks WHERE document_id = ? GROUP BY 1""",
            (doc_id,),
        ).fetchall()
        chunks = sum(count for _, count in counts)
        sections = sorted({section for section, _ in counts if section}, key=section_sort)
        filename = Path(path).name
        method = "map" if filename in config.section_maps else "detected"
        print(f"{filename} ({title})")
        print(f"  Pages: {pages} | Chunks: {chunks} | Figure pages: {figures}")
        print(f"  Sections ({method}): {', '.join(sections) or 'none'}")
        totals[0] += pages
        totals[1] += chunks
        totals[2] += figures
    print(f"Total: {len(documents)} documents | {totals[0]} pages | {totals[1]} chunks | {totals[2]} figure pages")


def print_hits(hits: list[Hit], show_text: bool = False) -> None:
    if not hits:
        print("No matching chunks.")
    for rank, hit in enumerate(hits, 1):
        print(
            f"{rank}. {document_title(hit)} | chunk={hit.chunk_id} "
            f"bm25_rank={hit.bm25_rank or '-'} vec_rank={hit.vec_rank or '-'} rrf={hit.rrf:.6f}"
            + (f" rerank={hit.rerank_score} (rrf #{hit.rrf_rank})" if hit.rerank_score is not None else "")
        )
        if show_text:
            print(hit.text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="rag")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest")
    ingest.add_argument("paths", nargs="+")
    ingest.add_argument("--no-embed", action="store_true", help="Use deterministic fake vectors locally.")
    commands.add_parser("stats")
    commands.add_parser("m3-backfill", help="Store bge-m3 rerank vectors for chunks indexed before they existed.")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true")
    search = commands.add_parser("search")
    search.add_argument("question")
    compare = commands.add_parser("eval-retrieval", help="Compare basic / translate / rerank retrieval.")
    compare.add_argument("--golden", default="eval/golden.jsonl,eval/golden_crosslang.jsonl")
    compare.add_argument("--config", type=Path, default=Path("config.yaml"))
    compare.add_argument("--out", type=Path, default=Path("eval/reports"))
    compare.add_argument("--limit", type=int)
    compare.add_argument("--modes", default="basic,translate,rerank,m3,m3_sonnet",
                         help="Comma-separated: basic, translate, rerank, m3, m3_sonnet, bge, bge_en, cascade, cascade_en.")
    ask = commands.add_parser("ask")
    ask.add_argument("question")
    image_options = ask.add_mutually_exclusive_group()
    image_options.add_argument("--images", choices=("on", "off"))
    image_options.add_argument("--image-mode", choices=("off", "auto", "tool"))
    for command in (ask, search):
        command.add_argument("--retrieval", choices=("basic", "translate", "rerank"))
    ask.add_argument("--verify", choices=("on", "off"))
    ask.add_argument("--k", type=int)
    ask.add_argument("--show-chunks", action="store_true")
    reset = commands.add_parser("reset")
    reset.add_argument("--yes", action="store_true")
    evaluation_arguments(commands.add_parser("eval"))
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.WARNING)

    try:
        if args.command == "serve":
            import uvicorn

            uvicorn.run("rag.api:create_app", factory=True, port=args.port, reload=args.reload)
            return 0
        if args.command == "eval-retrieval":
            from rag.eval_retrieval import run as compare_retrieval
            directory = compare_retrieval(args.config, [Path(p) for p in args.golden.split(",")], args.out, args.limit,
                                          tuple(m.strip() for m in args.modes.split(",") if m.strip()))
            print(f"Report: {directory}")
            return 0
        if args.command == "eval":
            return run_evaluation(args)
        config = Config.load()
        if args.command == "reset":
            if not args.yes:
                reset.error("pass --yes to delete data/")
            if config.data_dir.exists():
                shutil.rmtree(config.data_dir)
            print("Reset complete.")
            return 0
        if args.command == "stats":
            if config.db_path.is_file():
                with closing(open_db(config.db_path, config.embed_model, config.embed_dim)) as conn:
                    stats(conn, config)
            else:
                print("Total: 0 documents | 0 pages | 0 chunks | 0 figure pages")
            return 0

        if args.command == "m3-backfill":
            from rag.rerank_m3 import backfill
            embedder = BgeM3Embedder(config.embed_model)
            with closing(open_db(config.db_path, embedder.model, config.embed_dim)) as conn:
                total = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
                done = backfill(conn, embedder, progress=lambda n: print(f"{n} chunks", flush=True))
                print(f"Stored vectors for {done} chunks ({total} in the index).")
            return 0

        if args.command in {"ask", "search"}:
            if not args.question.strip():
                raise ValueError("Provide a nonempty question.")
            if not config.db_path.is_file():
                raise ValueError("No index found. Ingest PDFs before searching.")
            embedder = BgeM3Embedder(config.embed_model)
            with closing(open_db(config.db_path, embedder.model, config.embed_dim)) as conn:
                if args.retrieval:
                    config = replace(config, retrieval_mode=args.retrieval)
                if args.command == "search":
                    if config.retrieval_mode == "basic":
                        with conn:
                            conn.execute("BEGIN")
                            print_hits(retrieve(conn, config, embedder, args.question))
                    else:
                        with claude_client() as client:
                            hits, report = bilingual_retrieve(conn, config, embedder, args.question, client,
                                                              config.retrieval_mode)
                        if report["english"]:
                            print(f"English: {report['english']}")
                        print(f"translate {report['translate_ms']} ms · m3 {report.get('m3_ms', 0)} ms"
                              f" · rerank {report['rerank_ms']} ms"
                              + (f" · fallback: {', '.join(report['fallbacks'])}" if report["fallbacks"] else ""))
                        print_hits(hits)
                    return 0
                if args.k is not None:
                    config = replace(config, final_k=args.k)
                if config.final_k < 1:
                    raise ValueError("k must be positive.")
                mode = args.image_mode or {"on": "auto", "off": "off"}.get(args.images, config.image_mode)
                config = replace(config, image_mode=mode, verify=args.verify or config.verify)
                return print_answer(answer_events(conn, config, embedder, args.question), args.show_chunks)
            return 0

        embedder = FakeEmbedder() if args.no_embed else BgeM3Embedder(config.embed_model)
        model = embedder.model
        failed = False
        with closing(open_db(config.db_path, model, config.embed_dim)) as conn:
            for argument in args.paths:
                path = Path(argument)
                try:
                    result = ingest_pdf(path, conn, config, embedder)
                except Exception as exc:
                    print(f"Error indexing {path}: {exc}", file=sys.stderr)
                    failed = True
                    continue
                detail = ""
                if result.status == "indexed":
                    flagged = ", ".join(map(str, result.scrambled))
                    detail = f" | {result.pages} pages | {result.chunks} chunks | {len(result.scrambled)} potentially scrambled pages"
                    if flagged:
                        detail += f" ({flagged})"
                    detail += f" | embedding {result.embed_seconds:.2f}s"
                print(f"{path.name}: {result.status}{detail}", flush=True)
        return int(failed)
    except anthropic.APIStatusError as exc:
        parser.exit(1, f"Error: Claude API returned HTTP {exc.status_code}.\n")
    except anthropic.APIError:
        parser.exit(1, "Error: Claude API request failed.\n")
    except (OSError, ValueError, RuntimeError, sqlite3.Error, yaml.YAMLError, pymupdf.FileDataError) as exc:
        parser.exit(1, f"Error: {exc}\n")


def print_answer(events, show_chunks):
    printed = False
    for event in events:
        kind, data = event["type"], event["data"]
        if kind == "text":
            print(data["delta"], end="", flush=True)
            printed = True
            continue
        if printed:
            print()
            printed = False
        if kind == "hits" and show_chunks:
            print_hits([Hit(**hit) for hit in data], show_text=True)
        elif kind == "page_view":
            print(f'{data["mode"]}: {data["file"]} p{data["page"]}')
        elif kind == "citations":
            for cite in data:
                first, last = cite["pages"]
                pages = first if first == last else f"{first}–{last}"
                section = f' §{cite["section"]}' if cite["section"] else ""
                quote = " ".join(cite["text"].split())
                print(f'[{cite["number"]}] {cite["file"]} p{pages}{section} — {quote}')
        elif kind == "attempt":
            print(f'\n— 평가에서 문제가 보여 다시 답합니다 ({data["attempt"]}차) —')
        elif kind == "verify" and data["status"] == "error":
            print(f'검증: {data["message"]}')
        elif kind == "verify" and data["status"] == "done":
            scores = data.get("scores")
            if scores:
                print(f'평가: 질문 적합 {scores["relevance"]} · 완결 {scores["completeness"]} · '
                      f'명료 {scores["clarity"]} (5점 만점) — {data["comment"]}')
            if data["overall"] == "ok":
                print(f'검증: ✓ 모두 근거 확인 ({len(data["claims"])}개 주장, {data["elapsed"]:.1f}s)')
            else:
                flagged = [claim for claim in data["claims"] if claim["verdict"] != "supported"]
                print(f"검증: ⚠ {len(flagged)}건 확인 필요")
                for claim in flagged:
                    print(f'  - [{VERDICT_LABELS[claim["verdict"]]}] {claim["text"]}')
                    if claim["reason"]:
                        print(f'    {claim["reason"]}')
                    print(f'    출처: {", ".join(claim["sources"]) or "없음"}')
        elif kind == "usage":
            viewed = ", ".join(f'{item["file"]} p{item["page"]}' for item in data["viewed"])
            ttft = data["time_to_first_token"]
            print(
                f'Usage: input={data["input_tokens"]} output={data["output_tokens"]} '
                f'cache_read_input_tokens={data["cache_read_input_tokens"]} '
                f'cache_creation_input_tokens={data["cache_creation_input_tokens"]} '
                f'turns={data["turns"]} images={len(data["viewed"])} viewed=[{viewed}] '
                f'elapsed={data["elapsed"]:.2f}s time_to_first_token={f"{ttft:.2f}s" if ttft is not None else "n/a"}'
                + (f' attempts={data["attempts"]} cost=${data["cost_usd"]:.4f}' if "cost_usd" in data else "")
            )
        elif kind in {"refusal", "error"}:
            print(data["message"])
            return int(kind == "error")
    return 0
