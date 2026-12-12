# Task M6: session conversation history (until the page is left) + duplicate-question reuse

Project root (you built M1–M5 here). Read `src/rag/api.py` (`/api/ask`, `SharedEmbedder`), `src/rag/generate.py` (`build_content`, `generate`, `answer_events`), `web/src/App.vue`, `web/src/api.ts`.

## Goal
Within one page session, Claude knows the earlier questions and answers, so (a) a repeated question costs **zero** model tokens, and (b) a related or follow-up question is answered with the earlier context and without repeating what was already said. History lives only in the browser's memory: it disappears when the page is reloaded or closed. Nothing is stored on the server.

## 1. API
`POST /api/ask` body gains `history: list[{question: str, answer: str}]` (optional, default empty). The browser sends the completed exchanges of this page session, oldest first. Server-side limits: keep the **last 6** exchanges, truncate each `answer` to **1,200 characters** (cut at a sentence end where possible), drop exchanges whose answer is empty or was a refusal/error, total history ≤ 8,000 characters. Validate lengths with pydantic; reject nothing, just trim.

## 2. Duplicate detection (no model call)
Before retrieval, embed the new question and the (trimmed) history questions with the already loaded `SharedEmbedder` (bge-m3, normalized vectors) and take the cosine similarity to each. If the best similarity ≥ `duplicate_threshold` (config, default **0.92**) **and** the request's `image_mode` equals the mode of that earlier exchange (send `image_mode` per history item; treat missing as equal), do not retrieve and do not call Claude: emit
`event: duplicate` with `{"index": <history index>, "similarity": 0.95}` followed by `usage` (all zeros, `"duplicate": true`) and `done`.
Also accept `force: true` in the body to skip this check ("다시 묻기").
Tune the threshold with a quick offline check (no API): print similarities for ~10 pairs built from `eval/golden.jsonl` questions — exact repeats, paraphrases ("메테인의 결합각은?" vs "메테인 H-C-H 각도는 몇 도야?"), and different questions on the same topic (t16 vs t17) — and pick a threshold that catches repeats/close paraphrases but not different questions. Report the numbers.

## 3. History in the prompt (when not a duplicate)
- Retrieval stays on the current question only (unchanged).
- Content order in the single user message: one text block per earlier exchange (`[이전 질문 n] …\n[이전 답변 n] …`), put `cache_control: {"type": "ephemeral"}` on the **last history block** (so the next question reuses the cached system + history prefix), then the document blocks / images as today, then the question. Do **not** replay earlier turns as assistant messages (Opus 5.5 preserved-thinking checks make replayed assistant turns fragile); history is plain text inside the user turn.
- Add to the system prompt (only when history is present) one short paragraph: the earlier exchanges are context from this session; if the new question was already answered there, say so briefly and point to the earlier answer instead of repeating it; resolve references like "그건", "아까 그거" using the history; still cite the provided documents for any factual claim.
- Keep the system prompt text itself fixed per variant so it stays cacheable.
- Verification (`verify_answer`) is unchanged and still gets only the answer and the documents.

## 4. Web app
- Send `history` (completed exchanges of this page: question, answer text, image_mode) with each ask.
- On a `duplicate` event: show the new question bubble, and instead of a new answer a compact card: "앞에서 같은 질문에 답했어요 · 토큰 0" with a link that scrolls to and highlights the earlier answer, its citations shown in the source panel when clicked, and a **다시 묻기** button that re-sends with `force: true`.
- The usage line for normal answers already shows tokens; add "캐시 재사용 n" when `cache_read_input_tokens` > 0 so the saving is visible.
- Add a small "새 대화" button in the chat header that clears the in-memory history (with no confirm dialog; it is cheap to redo).
- No localStorage / sessionStorage: leaving or reloading the page ends the history, by design.

## Tests (no network)
History trimming rules; duplicate path emits `duplicate`/`usage`/`done` and never calls the generator or retrieval (fake embedder returning fixed vectors); `force` bypasses it; image_mode mismatch bypasses it; prompt assembly puts history blocks first with `cache_control` only on the last one and adds the system paragraph only when history exists; API accepts requests without `history` exactly as before.

## Live check (API budget: at most 4 Claude answer calls)
With `uv run rag serve` and a headless browser if available (else curl with a hand-built history): ask t16 → ask the exact same question (expect duplicate, 0 tokens) → ask a paraphrase (expect duplicate if above threshold, report) → ask a follow-up "그럼 암모니아는?" (expect a short answer that uses the history) → ask t21 (unrelated; check `cache_read_input_tokens` on this second-or-later normal call). Save `docs/verification/M6-report.md` (note: **docs/verification/**, which is in git) with the similarity table, each call's tokens/cache numbers, and screenshots in `docs/verification/screens/` if taken.

## Constraints
Edit only inside the project root; do not edit `docs/SPEC.md`, `samples/`, `eval/golden.jsonl`, `.env`; do not re-index; never print the API key; do not commit (I will). Stop any server you start.
