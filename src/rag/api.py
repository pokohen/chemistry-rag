import asyncio
import hashlib
import json
import logging
import os
import re
import queue
import shutil
import sqlite3
import time
import unicodedata
from contextlib import asynccontextmanager, closing
from dataclasses import asdict, replace
from pathlib import Path
from datetime import datetime, timezone
from threading import Event, Lock, Thread
from time import perf_counter
from typing import Literal
from uuid import uuid4

import anthropic
import pymupdf
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

from rag.config import Config
from rag.db import allocate_document_id, open_db
from rag.embed import BgeM3Embedder, Embedder
from rag.generate import REFUSAL_MESSAGE, answer_events, claude_client
from rag.ingest import ingest_pdf
from rag.lock import LOGIN_HASH_ENV, BudgetLock, valid_hash
from rag import qalog
from rag.graph import new_ledger
from rag.pricing import stage_cost
from rag.retrieve import display_name, retrieve


MAX_UPLOAD = 50 * 1024 * 1024
HISTORY_LIMIT = 8_000
ANSWER_LIMIT = 1_200
# Held against the daily budget while a question is being answered (a typical answer
# costs $0.15-0.35), so concurrent questions cannot all pass a nearly spent budget.
# The limit is soft: one answer that costs more than this can still go past it.
BUDGET_RESERVE_USD = 0.5
ImageMode = Literal["off", "auto", "tool"]
LOG = logging.getLogger("rag.api")


class AnswerSettings(BaseModel):
    """The settings an answer was actually produced with (R03)."""
    image_mode: ImageMode
    verify: bool
    retrieval_mode: Literal["basic", "translate", "rerank"]
    k: int
    # Server-side reranker, only in "rerank" mode (R10). Answers from before it
    # have none, so they are never mistaken for an answer from another reranker.
    reranker: str | None = None


def resolved_settings(options: Config) -> AnswerSettings:
    return AnswerSettings(image_mode=options.image_mode, verify=options.verify == "on",
                          retrieval_mode=options.retrieval_mode, k=options.final_k,
                          reranker=options.reranker if options.retrieval_mode == "rerank" else None)


def clip_answer(answer: str, limit: int) -> str:
    if len(answer) <= limit:
        return answer
    prefix = answer[:limit]
    end = max((match.end() for match in re.finditer(r"[.!?。！？]+[\"'”’)]*(?=\s)", answer[:limit + 1])
               if match.end() <= limit), default=0)
    return prefix[:end or limit].rstrip()


class HistoryExchange(BaseModel):
    question: str = Field(max_length=HISTORY_LIMIT)
    answer: str = Field(max_length=ANSWER_LIMIT)
    image_mode: ImageMode | None = None
    # Echoed back from the earlier answer's usage event. Without it the
    # exchange is still context, but never reused as a duplicate (R03).
    settings: AnswerSettings | None = None
    status: Literal["done", "refusal", "error"] = "done"

    @field_validator("settings", mode="before")
    @classmethod
    def unknown_settings_are_not_reusable(cls, value):
        # Settings from an older client (e.g. with "translate") stay valid
        # context but never make the exchange a duplicate candidate.
        if value is None or isinstance(value, AnswerSettings):
            return value
        try:
            return AnswerSettings.model_validate(value)
        except ValidationError:
            return None

    @field_validator("question", "answer", mode="before")
    @classmethod
    def trim_text(cls, value, info):
        if not isinstance(value, str):
            return value
        value = value.strip()
        return clip_answer(value, ANSWER_LIMIT) if info.field_name == "answer" else value[:HISTORY_LIMIT]


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    image_mode: ImageMode | None = None
    retrieval_mode: Literal["basic", "translate", "rerank"] | None = None
    translate: bool | Literal["on", "off"] | None = None  # older clients: on means "translate"
    verify: bool | Literal["on", "off"] | None = None
    k: int | None = Field(default=None, ge=3, le=10)
    history: list[HistoryExchange] = Field(default_factory=list)
    force: bool = False


def trim_history(history: list[HistoryExchange]) -> list[tuple[int, HistoryExchange]]:
    retained = []
    remaining = HISTORY_LIMIT
    first = max(0, len(history) - 6)
    for index in range(len(history) - 1, first - 1, -1):
        item = history[index]
        if not item.question or not item.answer or item.status != "done" or item.answer == REFUSAL_MESSAGE:
            continue
        answer = clip_answer(item.answer, remaining - 1) if remaining > 1 else ""
        question = item.question[:remaining - len(answer)].rstrip()
        if not answer or not question:
            break
        retained.append((index, item.model_copy(update={"question": question, "answer": answer})))
        remaining -= len(question) + len(answer)
    return retained[::-1]


class SharedEmbedder(Embedder):
    def __init__(self, embedder: Embedder):
        self.model, self.dim = embedder.model, embedder.dim
        self.encoder = embedder
        self.lock = Lock()

    def embed(self, texts, batch=16):
        # Lock per small batch so a question's embedding can run between
        # batches of a long indexing job instead of waiting for the whole file.
        vectors = []
        for start in range(0, len(texts), batch):
            with self.lock:
                vectors.extend(self.encoder.embed(texts[start:start + batch]))
        return vectors

    def encode(self, texts, batch=16):
        out = []
        for start in range(0, len(texts), batch):
            with self.lock:
                part = self.encoder.encode(texts[start:start + batch])
            if part is None:
                return None
            out.extend(part)
        return out


def create_app(config: Config | None = None, embedder: Embedder | None = None) -> FastAPI:
    config = config or Config.load()
    encoder = SharedEmbedder(embedder or BgeM3Embedder(config.embed_model))
    uploads = (config.data_dir / "uploads").resolve()
    log_path = config.data_dir / "logs.db"
    budget_lock = Lock()
    reservations: dict[int, tuple[str, float]] = {}  # request id -> (Korean day, held amount)

    unrecorded: dict[str, float] = {}  # Korean day -> cost whose log entry could not be written

    def spent(day: str) -> float:
        return qalog.day_cost(log_path, day) + unrecorded.get(day, 0.0)

    def admit(token: int, day: str, budget: float) -> str | None:
        """Check the day's spend plus answers in progress, and hold a share for this one.

        Returns why the question is refused, or None when it may run.
        """
        with budget_lock:
            cost = spent(day)
            if cost >= budget:
                return f"오늘 사용 한도(${budget:g})에 도달했어요. 내일 다시 질문해 주세요."
            if cost + sum(amount for held_day, amount in reservations.values() if held_day == day) >= budget:
                return "오늘 사용 한도가 거의 찼고, 다른 답변을 만드는 중이에요. 잠시 후 다시 질문해 주세요."
            reservations[token] = (day, BUDGET_RESERVE_USD)
            return None
    dist = (config.data_dir.parent / "web" / "dist").resolve()

    def connect():
        return closing(open_db(config.db_path, encoder.model, config.embed_dim))

    # One indexing worker per app lifespan processes uploads in order; parallel
    # jobs on a small server only fight over the CPU and the embedding lock.
    indexer: dict = {}

    def worker(jobs: queue.Queue):
        while True:
            job = jobs.get()
            try:
                if job is None:  # shutdown sentinel
                    return
                index_upload(*job)
            except Exception:  # never let one job stop the queue (R01)
                LOG.exception("Indexing worker error for document %s", job[0] if job else None)
            finally:
                jobs.task_done()

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        with connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            pending = conn.execute(
                """SELECT d.id, d.source_path FROM documents d JOIN document_jobs j ON j.document_id = d.id
                   WHERE j.status = 'indexing' ORDER BY d.id""").fetchall()
        jobs: queue.Queue = queue.Queue()
        thread = Thread(target=worker, args=(jobs,), name="indexer", daemon=True)
        indexer.update(jobs=jobs, thread=thread)
        app_.state.wait_for_indexing = jobs.join
        thread.start()
        for doc_id, path in pending:  # resume jobs interrupted by a restart
            jobs.put((doc_id, Path(path)))
        try:
            yield
        finally:
            # Let the active job finish; unstarted jobs stay 'indexing' in the
            # database and are queued again on the next start.
            while True:
                try:
                    jobs.get_nowait()
                except queue.Empty:
                    break
                jobs.task_done()
            jobs.put(None)
            await asyncio.to_thread(thread.join, 30)
            indexer.clear()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173"],
        allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"],
    )
    load_dotenv()
    budget_limit = config.daily_budget_usd
    login_hash = valid_hash(os.environ.get(LOGIN_HASH_ENV))
    if budget_limit and not login_hash:
        LOG.warning("%s is not set: the site stays open after the daily budget is spent", LOGIN_HASH_ENV)
    app.add_middleware(BudgetLock, login_hash=login_hash,
                       spent_out=lambda: budget_limit > 0 and spent(qalog.today()) >= budget_limit)

    @app.get("/api/health")
    def health():
        with connect() as conn:
            documents = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        try:
            with claude_client():
                credentials = True
        except Exception:
            credentials = False
        return {"ok": True, "documents": documents, "chunks": chunks,
                "embed_model": encoder.model, "credentials": credentials,
                "budget_lock": bool(budget_limit and login_hash),
                "defaults": resolved_settings(config).model_dump(exclude_none=True)}

    @app.get("/api/search")
    def search(q: str = Query(min_length=1, max_length=8000), k: int | None = Query(None, ge=3, le=10)):
        if not q.strip():
            raise HTTPException(422, "검색어를 입력해 주세요.")
        with connect() as conn, conn:
            conn.execute("BEGIN")
            return [asdict(hit) for hit in retrieve(conn, replace(config, final_k=k or config.final_k), encoder, q)]

    @app.post("/api/ask")
    async def ask(body: AskBody, request: Request):
        question = body.question.strip()
        if not question:
            raise HTTPException(422, "질문을 입력해 주세요.")
        admin = getattr(request.state, "admin", False)
        translate = body.translate
        options = replace(
            config, final_k=body.k or config.final_k, image_mode=body.image_mode or config.image_mode,
            retrieval_mode=body.retrieval_mode or (
                config.retrieval_mode if translate is None else ("translate" if translate in (True, "on") else "basic")),
            verify=config.verify if body.verify is None else ("on" if body.verify in (True, "on") else "off"),
        )
        history = trim_history(body.history)
        settings = resolved_settings(options)

        async def events():
            loop = asyncio.get_running_loop()
            queue = asyncio.Queue()
            cancelled = Event()

            def publish(event):
                if not cancelled.is_set():
                    loop.call_soon_threadsafe(queue.put_nowait, event)

            started = perf_counter()
            asked_at = datetime.now(timezone.utc)
            day = qalog.today(asked_at)
            ledger = new_ledger()
            entry = {"question": question, "settings": settings.model_dump(exclude_none=True), "status": "cancelled",
                     "retrieval": {"mode": options.retrieval_mode}}
            answer_turn = {"turn": None, "parts": []}

            def emit(event):
                """Publish an event and note what the question log needs from it."""
                try:
                    observe(event["type"], event["data"])
                except Exception:  # the log must never break an answer
                    LOG.exception("Could not note %s for the question log", event["type"])
                publish(event)

            def observe(kind, data):
                if kind == "attempt":
                    answer_turn.update(turn=None, parts=[])
                elif kind == "text":
                    entry.setdefault("ttft", perf_counter() - started)  # what the user waited
                    if answer_turn["turn"] != data["turn"]:
                        answer_turn.update(turn=data["turn"], parts=[])
                    answer_turn["parts"].append(data["delta"])
                elif kind == "hits":
                    entry["retrieval"]["sources"] = [
                        {"name": hit.get("name") or hit.get("filename"),
                         "page": hit.get("locator", {}).get("page"),
                         "section": hit.get("locator", {}).get("section")} for hit in data]
                elif kind == "retrieval" and data.get("status") == "done":
                    entry["retrieval"].update(english=data.get("english", ""), fallbacks=data.get("fallbacks", []))
                elif kind == "usage":
                    entry["evaluations"] = data.get("evaluations", [])
                elif kind == "duplicate":
                    entry["status"] = "duplicate"
                elif kind == "done" and entry["status"] != "duplicate":
                    entry["status"] = "done"
                elif kind in {"error", "refusal"}:
                    entry.update(status=kind, message=data.get("message"))

            def save_log():
                # Cost comes from the ledger, which every completed Claude call updates,
                # so a stopped or failed request is still charged for what it used.
                entry.update(answer="".join(answer_turn["parts"]), elapsed=perf_counter() - started,
                             stages=ledger["stages"], cost_usd=stage_cost(ledger["stages"]),
                             attempts=ledger["attempts"], partial=ledger["partial"])
                try:
                    qalog.record(log_path, entry, now=asked_at)
                except Exception:
                    LOG.exception("Could not write the question log")
                    with budget_lock:  # still counts against the day
                        unrecorded[day] = unrecorded.get(day, 0.0) + entry["cost_usd"]

            def produce():
                try:
                    budget = options.daily_budget_usd
                    # The admin may go on past the limit that locked the site.
                    refused = admit(id(entry), day, budget) if budget and not admin else None
                    if refused:
                        emit({"type": "error", "data": {"message": refused}})
                        entry["status"] = "budget"  # not a failure of the answer pipeline
                        return
                    # Reuse only answers made with the same settings; changing a
                    # control (e.g. turning verification on) must run again.
                    matching = [(index, item.question) for index, item in history
                                if item.settings == settings]
                    if matching and not body.force:
                        current, *previous = encoder.embed([question, *(q for _, q in matching)])
                        similarity, index = max(
                            (min(1.0, sum(a * b for a, b in zip(current, vector))), index)
                            for (index, _), vector in zip(matching, previous)
                        )
                        if similarity >= options.duplicate_threshold:
                            emit({"type": "duplicate", "data": {"index": index, "similarity": similarity}})
                            emit({"type": "usage", "data": {
                                "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                                "cache_creation_input_tokens": 0, "turns": 0, "viewed": [], "elapsed": 0,
                                "time_to_first_token": 0, "duplicate": True, "settings": settings.model_dump(exclude_none=True),
                            }})
                            emit({"type": "done", "data": {}})
                            return
                    context = {"history": [(item.question, item.answer) for _, item in history]} if history else {}
                    with connect() as conn, closing(
                        answer_events(conn, options, encoder, question, cancelled, ledger=ledger, **context)
                    ) as stream:
                        for event in stream:
                            if cancelled.is_set():
                                break
                            if event["type"] == "usage":
                                # An answer made after a translate/rerank fallback is not what
                                # these settings normally produce, so it is not offered for reuse.
                                degraded = bool(event["data"].get("retrieval", {}).get("fallbacks"))
                                event = {**event, "data": {**event["data"],
                                                           "settings": None if degraded else settings.model_dump(exclude_none=True)}}
                            emit(event)
                except anthropic.APIStatusError as exc:
                    emit({"type": "error", "data": {"message": f"Claude 요청 실패 (HTTP {exc.status_code})"}})
                except anthropic.APIError:
                    emit({"type": "error", "data": {"message": "Claude에 연결할 수 없습니다."}})
                except ValueError as exc:
                    message = "응답 생성에 실패했습니다."
                    if str(exc).startswith("Claude credentials are unavailable."):
                        message = "서버에서 Claude 인증 정보를 설정해 주세요."
                    emit({"type": "error", "data": {"message": message}})
                except Exception:
                    LOG.exception("Answer stream failed")
                    emit({"type": "error", "data": {"message": "응답 생성에 실패했습니다."}})
                finally:
                    save_log()
                    with budget_lock:  # the recorded cost now counts instead of the hold
                        reservations.pop(id(entry), None)
                    publish(None)

            Thread(target=produce, name="rag-answer", daemon=True).start()
            try:
                while not await request.is_disconnected():
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=0.25)
                    except TimeoutError:
                        continue
                    if event is None:
                        break
                    yield f'event: {event["type"]}\ndata: {json.dumps(event["data"], ensure_ascii=False)}\n\n'
            finally:
                cancelled.set()

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/logs")
    def logs(limit: int = Query(30, ge=1, le=200), before: int | None = Query(None, ge=1, le=2**63 - 1)):
        budget = config.daily_budget_usd
        return {"items": qalog.list_entries(log_path, limit, before),
                "budget": {"day": qalog.today(), "spent": spent(qalog.today()), "limit": budget}}

    @app.get("/api/logs/summary")
    def logs_summary(days: int = Query(14, ge=1, le=90)):
        return qalog.summary(log_path, days)

    @app.get("/api/logs/{entry_id:int}")
    def log_entry(entry_id: int):
        item = qalog.get_entry(log_path, entry_id) if 1 <= entry_id < 2**63 else None
        if not item:
            raise HTTPException(404, "기록을 찾을 수 없습니다.")
        return item

    @app.get("/api/documents")
    def documents():
        with connect() as conn, conn:
            conn.execute("BEGIN")
            rows = conn.execute("""SELECT d.id, source_path, title, COALESCE(j.status, 'ready')
                                   FROM documents d LEFT JOIN document_jobs j ON j.document_id = d.id
                                   ORDER BY d.id""").fetchall()
            result = []
            for doc_id, path, title, status in rows:
                pages, figures = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(has_figures), 0) FROM page_images WHERE document_id = ?",
                    (doc_id,),
                ).fetchone()
                sections = conn.execute(
                    """SELECT json_extract(locator, '$.section'), COUNT(*)
                       FROM chunks WHERE document_id = ? GROUP BY 1 ORDER BY MIN(ord)""", (doc_id,)
                ).fetchall()
                result.append({"id": doc_id, "file": Path(path).name, "title": title,
                               "name": display_name(Path(path).name, title), "pages": pages,
                               "chunks": sum(count for _, count in sections), "figure_pages": figures,
                               "sections": [section for section, _ in sections if section], "status": status})
            return result

    def index_upload(doc_id, path):
        try:
            with connect() as conn:
                if ingest_pdf(path, conn, config, encoder, reserved_id=doc_id).status == "indexed":
                    return
        except Exception:
            LOG.exception("Indexing failed for document %s", doc_id)
        mark_failed(doc_id)

    def mark_failed(doc_id, attempts=3):
        # A busy or briefly unavailable database should not leave the job stuck
        # in 'indexing'; if it stays unavailable the row is retried on restart.
        for attempt in range(attempts):
            try:
                with connect() as conn, conn:
                    conn.execute("UPDATE document_jobs SET status = 'error' WHERE document_id = ?", (doc_id,))
                return
            except sqlite3.Error:
                LOG.warning("Could not record failure for document %s (attempt %d)", doc_id, attempt + 1)
                time.sleep(0.5 * (attempt + 1))

    @app.post("/api/documents", status_code=202)
    def upload(file: UploadFile):
        name = unicodedata.normalize("NFC", Path((file.filename or "").replace("\\", "/")).name)
        if not name.lower().endswith(".pdf"):
            raise HTTPException(415, "PDF 파일만 올릴 수 있습니다.")
        if file.size is not None and file.size > MAX_UPLOAD:
            raise HTTPException(413, "파일은 50 MB 이하여야 합니다.")
        path = uploads / uuid4().hex / name
        path.parent.mkdir(parents=True)
        keep = False
        try:
            digest = hashlib.sha256()
            size = 0
            with path.open("xb") as dst:
                while data := file.file.read(1024 * 1024):
                    size += len(data)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, "파일은 50 MB 이하여야 합니다.")
                    digest.update(data)
                    dst.write(data)
            try:
                with pymupdf.open(path) as pdf:
                    if not pdf.is_pdf or pdf.needs_pass or not pdf.page_count:
                        raise ValueError
            except (pymupdf.FileDataError, ValueError):
                raise HTTPException(415, "열 수 있는 PDF 파일을 올려 주세요.") from None

            checksum = digest.hexdigest()
            with connect() as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                existing = conn.execute("SELECT id FROM documents WHERE sha256 = ?", (checksum,)).fetchone()
                if existing:
                    return {"id": existing[0]}
                doc_id = allocate_document_id(conn)
                conn.execute(
                    "INSERT INTO documents(id, source_path, source_type, title, sha256) VALUES (?, ?, 'pdf', ?, ?)",
                    (doc_id, str(path), path.stem, checksum),
                )
                conn.execute("INSERT INTO document_jobs VALUES (?, 'indexing')", (doc_id,))
            keep = True
            indexer["jobs"].put((doc_id, path))
            return {"id": doc_id}
        finally:
            if not keep:
                shutil.rmtree(path.parent)

    @app.delete("/api/documents/{doc_id}")
    def delete_document(doc_id: int):
        if not 1 <= doc_id < 2**63:
            raise HTTPException(404, "문서를 찾을 수 없습니다.")
        with connect() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT source_path, status FROM documents d LEFT JOIN document_jobs j
                   ON j.document_id = d.id WHERE d.id = ?""", (doc_id,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "문서를 찾을 수 없습니다.")
            path, status = row
            if status == "indexing":
                raise HTTPException(409, "색인이 완료된 뒤 삭제해 주세요.")
            conn.execute("DELETE FROM chunks_vec WHERE chunk_id IN (SELECT id FROM chunks WHERE document_id = ?)",
                         (doc_id,))
            conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            for folder in ("pages", "debug"):
                directory = config.data_dir / folder / str(doc_id)
                if directory.exists():
                    shutil.rmtree(directory)
            source = Path(path)
            if source.absolute().is_relative_to(uploads) and source.resolve().is_relative_to(uploads):
                source.unlink(missing_ok=True)
                if source.parent.resolve() != uploads and source.parent.is_dir() and not any(source.parent.iterdir()):
                    source.parent.rmdir()
        return {"id": doc_id}

    @app.get("/api/pages/{doc_id:int}/{page:int}")
    def page_image(doc_id: int, page: int):
        if not (1 <= doc_id < 2**63 and 1 <= page < 2**63):
            raise HTTPException(404, "페이지를 찾을 수 없습니다.")
        with connect() as conn:
            row = conn.execute("SELECT path FROM page_images WHERE document_id = ? AND page = ?", (doc_id, page)).fetchone()
        if row:
            path = Path(row[0]).resolve()
            if path.is_relative_to((config.data_dir / "pages").resolve()) and path.is_file():
                return FileResponse(path, media_type="image/png")
        raise HTTPException(404, "페이지를 찾을 수 없습니다.")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        asset = (dist / path).resolve()
        if not asset.is_relative_to(dist):
            raise HTTPException(404)
        if asset.is_file() and asset.name != "index.html":
            # Vite puts a content hash in every asset name, so these never change.
            cache = "public, max-age=31536000, immutable" if asset.parent.name == "assets" else "no-cache"
            return FileResponse(asset, headers={"Cache-Control": cache})
        if (dist / "index.html").is_file():
            # Always revalidate the page so a deploy is picked up on the next load.
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><meta charset=utf-8><p>웹 앱을 빌드해 주세요. "
                            "<code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code></p>")

    return app
