import base64
import re
import sqlite3
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from threading import Event
from time import perf_counter
from typing import Literal, TypedDict

import anthropic
from dotenv import load_dotenv
from PIL import Image

from rag.config import Config
from rag.embed import Embedder
from rag.rerank import bilingual_retrieve
from rag.retrieve import Hit, display_name
from rag.verify import ERROR_MESSAGE, USAGE_FIELDS, verify_answer


SYSTEM_PROMPT = (
    "제공된 문서에 근거해서만 답하세요. 문서에 답의 근거가 없으면 "
    "문서에서 확인할 수 없다고 명확히 말하세요. 그림을 근거로 쓸 때는 "
    "해당 PDF 페이지 번호를 밝히세요. 한국어로 답하세요. "
    "문서 제목 앞의 [D1] 같은 참조 번호는 페이지를 요청할 때만 쓰고, "
    "답변에서는 문서 이름으로 가리키세요."
)
HISTORY_PROMPT = (
    "\n\n이전 질문과 답변은 이 대화의 맥락입니다. 새 질문에 이미 답했다면 반복하지 말고 "
    "그 답변을 짧게 가리키세요. ‘그건’, ‘아까 그거’ 같은 표현은 앞선 대화에서 뜻을 찾으세요. "
    "짧은 후속 질문에는 새로 묻는 내용만 두세 문장으로 답하세요. "
    "사실을 말할 때는 여전히 제공된 문서를 인용하세요."
)
REFUSAL_MESSAGE = "Claude가 이 요청에 대한 답변을 거절했습니다."
VIEW_PAGE = {
    "name": "view_page",
    "description": (
        "Show the full-page image of one PDF page from the provided documents. "
        "Use it when the answer depends on a figure, diagram, structure drawing or table "
        "that the text extract does not capture. Give the document reference shown in square "
        "brackets at the start of each document title (for example D1) and the PDF page number."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"doc": {"type": "string", "description": "Document reference such as D1"},
                       "page": {"type": "integer"}},
        "required": ["doc", "page"],
        "additionalProperties": False,
    },
    "strict": True,
    "eager_input_streaming": True,
}


class AnswerEvent(TypedDict):
    type: Literal["hits", "page_view", "text", "citations", "verify", "usage", "done", "refusal", "error"]
    data: dict | list


def claude_client(**options) -> anthropic.Anthropic:
    load_dotenv()
    client = anthropic.Anthropic(**options)
    if not (client.api_key or client.auth_token or client.credentials):
        client.close()
        raise ValueError("Claude credentials are unavailable. Set ANTHROPIC_API_KEY or run ant auth login.")
    return client


def page_range(hit: Hit) -> tuple[int, int]:
    pages = hit.locator.get("pages")
    if pages is not None:
        first, last = pages
        return first, last
    page = hit.locator["page"]
    return page, page


def document_refs(hits: Sequence[Hit]) -> dict[int, str]:
    """A short reference (D1, D2, ...) per document, in hit order.

    Two books can share a file name (LibreTexts downloads are all "Full.pdf"),
    so Claude names a document by this reference when it asks for a page.
    """
    refs: dict[int, str] = {}
    for hit in hits:
        refs.setdefault(hit.document_id, f"D{len(refs) + 1}")
    return refs


def hit_name(hit: Hit) -> str:
    return hit.name or Path(hit.filename).stem.replace("_", " ")


def document_title(hit: Hit, ref: str | None = None) -> str:
    first, last = page_range(hit)
    page = str(first) if first == last else f"{first}–{last}"
    section = hit.locator.get("section")
    prefix = f"[{ref}] " if ref else ""
    return f"{prefix}{hit_name(hit)} p{page}" + (f" §{section}" if section else "")


def terms(text: str) -> set[str]:
    return set(re.findall(r"[0-9]+(?:\.[0-9]+)+|[^\W_]+", unicodedata.normalize("NFC", text).casefold()))


def select_pages(conn, hits, question, limit, data_dir):
    selected = {}
    question_terms = terms(question)
    for hit in hits:
        if len(selected) >= limit:
            break
        first, last = page_range(hit)
        candidates = []
        for page, path in conn.execute(
            """SELECT page, path FROM page_images
               WHERE document_id = ? AND page BETWEEN ? AND ? AND has_figures = 1""",
            (hit.document_id, first, last),
        ):
            if (hit.document_id, page) in selected:
                continue
            clean = data_dir / "debug" / str(hit.document_id) / f"page-{page}.clean.txt"
            overlap = len(question_terms & terms(clean.read_text(encoding="utf-8"))) if clean.is_file() else 0
            candidates.append((-overlap, page, path))
        if candidates:
            _, page, path = min(candidates)
            selected[hit.document_id, page] = (hit.document_id, hit.filename, page, path)
    return list(selected.values())


def image_block(path):
    with Image.open(path) as image, BytesIO() as output:
        image.thumbnail((1568, 1568), Image.Resampling.LANCZOS)
        image.save(output, format="PNG")
        data = base64.b64encode(output.getvalue()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}


def build_content(hits, question, pages, history=()):
    content = [
        {"type": "text", "text": f"[이전 질문 {n}] {earlier_question}\n[이전 답변 {n}] {answer}"}
        for n, (earlier_question, answer) in enumerate(history, 1)
    ]
    if content:
        content[-1]["cache_control"] = {"type": "ephemeral"}
    refs = document_refs(hits)
    names = {hit.document_id: hit_name(hit) for hit in hits}
    content.extend(
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": hit.text},
            "title": document_title(hit, refs[hit.document_id]),
            "citations": {"enabled": True},
        }
        for hit in hits
    )
    labels = []
    for doc_id, filename, page, path in pages:
        content.append(image_block(path))
        labels.append(f"{len(labels) + 1}. [{refs.get(doc_id, '?')}] {names.get(doc_id, filename)} p{page}")
    if labels:
        question = "첨부 이미지 순서와 PDF 페이지\n" + "\n".join(labels) + "\n\n" + question
    content.append({"type": "text", "text": question})
    return content


def resolve_page(conn, payload, refs: dict[int, str]):
    """Find the requested page among the documents given to Claude, by reference (D1, D2, ...)."""
    if not isinstance(payload, dict) or set(payload) != {"doc", "page"}:
        return None
    doc, page = payload["doc"], payload["page"]
    if not isinstance(doc, str) or type(page) is not int or not 1 <= page < 2**63:
        return None
    wanted = doc.strip().strip("[]").upper()
    doc_id = next((doc_id for doc_id, ref in refs.items() if ref == wanted), None)
    if doc_id is None:
        return None
    row = conn.execute(
        """SELECT d.source_path, p.path FROM documents d
           JOIN page_images p ON p.document_id = d.id WHERE d.id = ? AND p.page = ?""", (doc_id, page),
    ).fetchone()
    return (doc_id, Path(row[0]).name, page, row[1]) if row else None


def citation_data(message, hits, positions, viewed):
    citations = {}
    offsets = []
    length = 0
    for index, block in enumerate(message.content):
        if block.type != "text":
            continue
        length += len(block.text)
        for i, citation in enumerate(block.citations or []):
            doc = getattr(citation, "document_index", None)
            if doc is None or not 0 <= doc < len(hits):
                continue
            hit = hits[doc]
            first, last = page_range(hit)
            page = next((item["page"] for item in viewed
                         if item["document_id"] == hit.document_id and first <= item["page"] <= last), first)
            quote = citation.cited_text
            key = doc, quote
            item = citations.setdefault(key, {
                "number": len(citations) + 1, "document_index": doc, "document_id": hit.document_id,
                "file": hit.filename, "name": hit.name, "page": page, "pages": [first, last],
                "section": hit.locator.get("section"), "text": quote, "offsets": [],
            })
            position = positions.get((index, i), length)
            if position not in item["offsets"]:
                item["offsets"].append(position)
    return list(citations.values())


def generate(
    client: anthropic.Anthropic, conn: sqlite3.Connection, hits: list[Hit], question: str,
    config: Config, cancelled: Event, *, history: Sequence[tuple[str, str]] = (),
) -> Iterator[AnswerEvent]:
    if cancelled.is_set():
        return
    mode = config.image_mode
    cap = config.image_pages
    pages = select_pages(conn, hits, question, cap, config.data_dir) if mode == "auto" else []
    messages = [{"role": "user", "content": build_content(hits, question, pages, history)}]
    viewed = []

    names = {hit.document_id: hit.name for hit in hits}
    refs = document_refs(hits)

    def page_event(item):
        doc_id, filename, page, _ = item
        data = {"document_id": doc_id, "file": filename, "name": names.get(doc_id, ""), "page": page, "mode": mode}
        viewed.append(data)
        return {"type": "page_view", "data": data}

    for item in pages:
        yield page_event(item)
    prompt = SYSTEM_PROMPT + (HISTORY_PROMPT if history else "")
    if mode == "tool":
        prompt += (
            " PDF에서 추출한 텍스트에는 그림이 빠져 있으므로 답이 그림에 의존하면 "
            f"답변 전에 해당 페이지를 view_page로 확인하세요(최대 {cap}쪽)."
        )
    start = perf_counter()
    first_token = None
    totals = dict.fromkeys(USAGE_FIELDS, 0)
    terminal = None
    api_failure = None
    for turn in range(1, 5 if mode == "tool" else 2):
        if cancelled.is_set():
            return
        positions = {}
        citation_counts = {}
        length = 0
        try:
            with client.beta.messages.stream(
                model="claude-opus-5-5", max_tokens=16000, thinking={"type": "adaptive"},
                output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=[{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}],
                messages=messages, **({"tools": [VIEW_PAGE]} if mode == "tool" else {}),
            ) as stream:
                for event in stream:
                    if cancelled.is_set():
                        return
                    if event.type == "content_block_stop":
                        # citations_delta arrives before the cited text, so anchor
                        # the footnote where the cited block ends instead.
                        for i in range(citation_counts.get(event.index, 0)):
                            positions[event.index, i] = length
                        continue
                    if event.type != "content_block_delta":
                        continue
                    if event.delta.type == "text_delta":
                        if first_token is None:
                            first_token = perf_counter() - start
                        delta = event.delta.text
                        length += len(delta)
                        yield {"type": "text", "data": {"delta": delta, "turn": turn}}
                    elif event.delta.type == "citations_delta":
                        i = citation_counts.get(event.index, 0)
                        positions[event.index, i] = length
                        citation_counts[event.index] = i + 1
                message = stream.get_final_message()
        except anthropic.APIError as exc:
            api_failure = exc
            break
        except ValueError as exc:
            if not str(exc).startswith("Unable to parse tool parameter JSON from model."):
                raise
            terminal = ("error", "페이지 도구의 요청을 해석할 수 없습니다.")
            break

        for key in totals:
            totals[key] += getattr(message.usage, key) or 0
        if message.stop_reason == "refusal":
            terminal = ("refusal", REFUSAL_MESSAGE)
            break
        if message.stop_reason == "max_tokens":
            terminal = ("error", "모델의 응답 토큰 한도에 도달했습니다.")
            break
        if message.stop_reason != "tool_use" or mode != "tool":
            answer_elapsed = perf_counter() - start
            yield {"type": "citations", "data": citation_data(message, hits, positions, viewed)}
            if config.verify == "on" and not cancelled.is_set():
                yield {"type": "verify", "data": {"status": "running"}}
                if cancelled.is_set():
                    return
                answer = "".join(block.text for block in message.content if block.type == "text")
                try:
                    verified = verify_answer(client, question, answer, messages)
                except (anthropic.APIError, ValueError):
                    verified = {"status": "error", "message": ERROR_MESSAGE}
                if cancelled.is_set():
                    return
                yield {"type": "verify", "data": verified}
            break
        if turn == 4:
            terminal = ("error", "모델 호출 한도에 도달했습니다.")
            break
        messages.append({"role": "assistant", "content": message.content})
        results = []
        for block in message.content:
            if cancelled.is_set():
                return
            if block.type != "tool_use":
                continue
            result = {"type": "tool_result", "tool_use_id": block.id}
            if len(viewed) >= cap:
                result.update(is_error=True, content="page limit reached, answer from what you have")
            elif block.name != "view_page" or not (item := resolve_page(conn, block.input, refs)):
                known = ", ".join(refs.values()) or "none"
                result.update(is_error=True, content=f"Unknown document reference or page. Use one of: {known}")
            else:
                doc_id, filename, page, path = item
                try:
                    image = image_block(path)
                except OSError:
                    result.update(is_error=True, content="Stored page image is unavailable")
                else:
                    label = f"[{refs[doc_id]}] {names.get(doc_id) or Path(filename).stem} p{page}"
                    result["content"] = [image, {"type": "text", "text": label}]
                    yield page_event(item)
            results.append(result)
        messages.append({"role": "user", "content": results})

    yield {"type": "usage", "data": {
        **totals, "turns": turn, "viewed": viewed,
        "elapsed": perf_counter() - start if terminal or api_failure else answer_elapsed,
        "time_to_first_token": first_token,
    }}
    if api_failure:
        raise api_failure
    if terminal:
        yield {"type": terminal[0], "data": {"message": terminal[1]}}
    else:
        yield {"type": "done", "data": {}}


def answer_events(
    conn: sqlite3.Connection, config: Config, embedder: Embedder, question: str,
    cancelled: Event | None = None, *, client: anthropic.Anthropic | None = None,
    history: Sequence[tuple[str, str]] = (),
) -> Iterator[AnswerEvent]:
    cancelled = cancelled if cancelled is not None else Event()
    with (claude_client() if client is None else nullcontext(client)) as client:
        mode = config.retrieval_mode
        if mode != "basic":
            yield {"type": "retrieval", "data": {"status": "running", "mode": mode}}
        if cancelled.is_set():
            return
        hits, report = bilingual_retrieve(conn, config, embedder, question, client, mode, cancelled)
        if cancelled.is_set():
            return
        if mode != "basic":
            yield {"type": "retrieval", "data": {"status": "done", **report}}
        yield {"type": "hits", "data": [asdict(hit) for hit in hits]}
        for event in generate(client, conn, hits, question, config, cancelled, history=history):
            if event["type"] == "usage" and mode != "basic":
                event = {**event, "data": {**event["data"], "retrieval": report}}
            yield event
