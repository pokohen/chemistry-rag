# Task M3b + M4: image modes (auto / tool) and the Vue 3 + FastAPI web app

Project root: the project root (you built M1–M3 here). Read `docs/SPEC.md` **v0.4** §8 and §9 first, and `data/verification/M2-report.md` for why this exists: in M2 the expected figure pages (LibreTexts p73, p78) were in hits 5–6, but all 3 image slots went to pages of hit 1, so i01 and i04 failed with images on.

This is a **class submission**: the web app must be clean, work end to end, and start with one command.

Do **Part A first and verify it** before starting Part B. Part B calls into Part A's code.

---

## Part A — image modes (Python core)

Replace `images: on|off` with `image_mode: off | auto | tool` in `config.yaml` (default `auto`). Keep reading the old key: `on` → `auto`, `off` → `off`. Keep `image_pages: 3` as the per-question page cap for both modes. CLI: `rag ask ... --image-mode off|auto|tool` (keep `--images on|off` as an alias).

### A1. `auto` — fix the selection rule
- Allot **at most one page per hit**, walking hits in rank order, until `image_pages` pages are chosen. Skip a page that is already chosen.
- Within a hit that spans several pages, pick the page by: `has_figures=1` first, then the most overlap between the question's terms and that page's cleaned text (from the debug text or the stored chunk text per page — whichever you already have), then the lower page number.
- Skip hits that have no figure page at all, so their slot goes to the next hit.
- Unit-test the M2 failure case with fixtures: hit 1 spans 3 figure pages, the expected page is in hit 6 → the expected page must be chosen.

### A2. `tool` — Claude asks for pages
- First request: document blocks only (no images), plus one client tool:
  ```json
  {"name": "view_page",
   "description": "Show the full-page image of one PDF page from the provided documents. Use it when the answer depends on a figure, diagram, structure drawing or table that the text extract does not capture. Give the file name and page number exactly as in the document titles.",
   "input_schema": {"type": "object", "properties": {"file": {"type": "string"}, "page": {"type": "integer"}}, "required": ["file", "page"], "additionalProperties": false},
   "strict": true,
   "eager_input_streaming": true}
  ```
  `tool_choice` stays default (`auto`) — **forced tool choice returns a 400 on `claude-opus-5-5`.**
- Add one sentence to the system prompt only in tool mode: the text was extracted from PDFs and misses figures; if the answer depends on a figure, call `view_page` for that page before answering; at most 3 pages.
- Manual loop (not the tool runner, because we stream events to the UI). Per turn: stream it, `get_final_message()`, then:
  - `stop_reason == "refusal"` → stop, show notice, run no tools. `"max_tokens"` → stop with an error, run no tools.
  - Append the **whole** `response.content` as the assistant turn, unmodified (it contains thinking blocks; editing or dropping them breaks the next request).
  - For each `tool_use`: validate the input yourself (`file` is a string matching an indexed document's file name, after NFC normalization; `page` is an int within range). Invalid → `tool_result` with `is_error: true` and a short message. Valid → `tool_result` whose content is `[{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}, {"type": "text", "text": "<file> p<page>"}]`, downscaled so the long side ≤ 1568 px (reuse A1's helper).
  - Cap: 3 pages per question and 4 model turns. Past the cap, answer the tool with `is_error: true` "page limit reached, answer from what you have".
  - Wrap the stream consumption to catch only the SDK's JSON `ValueError` for an unparseable tool input; rethrow typed API errors.
- Same request settings as M2 on every turn (`claude-opus-5-5`, streaming, adaptive thinking, `effort: medium` explicit, `max_tokens` 16000, system prompt with `cache_control`, beta `server-side-fallback-2026-07-01` + `fallbacks="default"`). Citations come from the final turn's text blocks.
- Usage line: sum input/output/cache tokens over all turns; also print turns and pages viewed (`viewed=[file p73, ...]`).

### A3. One generator for CLI and API
Refactor generation into a generator that yields typed events, and make the CLI a thin printer over it, so Part B reuses it as is:
`hits` (ranked hits with scores) → `page_view` (file, page, mode=auto|tool) → `text` (delta) → `citations` (list) → `usage` (dict) → `done`; or `refusal` / `error`.

### A verification (API budget: at most **8** `rag ask` runs for Part A)
- `uv run pytest -q`.
- i01 and i04 with `--image-mode auto`, then with `--image-mode tool`; t16 with `--image-mode tool` (should answer without viewing any page, or view at most one). For each: answer, footnotes, usage line, pages sent/viewed, and whether the answer matches `eval/golden.jsonl`.
- If a case still fails, say why (retrieval miss vs selection miss vs the model misreading the figure) — don't tune further.

---

## Part B — FastAPI + Vue 3 web app

### B1. API (`src/rag/api.py`, FastAPI + uvicorn)
- `uv run rag serve [--port 8000] [--reload]`. Serves the API under `/api` and the built Vue app (`web/dist`) at `/`, with SPA fallback to `index.html`. If `web/dist` is missing, `/` shows a short message telling you to run the web build.
- `POST /api/ask` body `{question, image_mode?, translate?, k?}` → `text/event-stream`. One SSE event per generator event from A3 (`event: <type>`, `data: <json>`). Run the blocking generator in a worker thread so the event loop isn't blocked. If the client disconnects, stop the generation.
- `GET /api/search?q=&k=` → retrieval only, no Claude call.
- `GET /api/documents` → id, file name, title, pages, chunks, figure pages, sections, status. `POST /api/documents` (multipart, PDF only, ≤ 50 MB) → saves under `data/uploads/`, ingests in a background task, returns the document id; status moves `indexing` → `ready` | `error`. Duplicate content (same sha256) returns the existing document. `DELETE /api/documents/{id}` → removes rows, vectors, FTS rows, PNGs, debug text, and the uploaded file (only files under `data/uploads/`; never delete files in `samples/` or `~/Downloads`).
- `GET /api/pages/{doc_id}/{page}` → the stored PNG. Resolve the path from the DB only; never build it from user input.
- `GET /api/health` → `{ok, documents, chunks, embed_model, credentials: true|false}`. `credentials` only says whether a Claude credential is configured — **never return, log, or print the key or any part of it.**
- Load the bge-m3 model once at startup (or lazily once), not per request. One SQLite connection per request or thread; uploads and asks may run concurrently.
- CORS only for the Vite dev server origin (`http://localhost:5173`).

### B2. Web app (`web/`, Vue 3 + Vite + TypeScript, `<script setup>`)
- No UI framework is required; plain CSS with a small set of CSS variables is fine. If you want a markdown renderer for answers, use `markdown-it` with HTML disabled (answers are model output: never inject raw HTML).
- Dev: `npm run dev` with a Vite proxy from `/api` to `http://localhost:8000`. Prod: `npm run build` → `web/dist`.
- SSE over POST: use `fetch` + a `ReadableStream` reader that parses `event:`/`data:` lines (EventSource can't POST). Support a Stop button (AbortController).
- Layout (three columns on desktop, stacked under 900 px):
  - **Left — documents & settings:** document list (name, pages, chunks, status badge; delete button with a confirm step inside the page, not `window.confirm`), drag-and-drop PDF upload with progress and status polling, settings: image mode (off/auto/tool segmented control), question translation toggle, top-k (3–10).
  - **Center — chat:** messages; the answer streams in; numbered footnote markers `[1]` placed after the cited sentence, clickable; a small line under each answer: `turns · pages viewed · tokens · cache read · time to first token`. When the model is calling `view_page`, show an inline status chip "p73 페이지를 보는 중…". Empty state with 4 example question buttons taken from `eval/golden.jsonl` (t16, t21, i04, u01). Show refusals and errors as inline notices, not alerts.
  - **Right — sources:** for the selected answer, each citation: file, page, section, the cited text, and the page image thumbnail; click → lightbox with the full page. Also list the page images that were sent (auto) or viewed (tool), marked as such.
  - **Debug tab** (toggle in the right column): the retrieved hits with BM25 rank, vector rank and RRF score, and the raw usage numbers.
- UI copy in Korean. Keyboard: Enter sends, Shift+Enter newline. Visible focus styles; buttons have labels; images have alt text (`<file> p<page>`).
- Keep it small and readable — this is a class submission; a reviewer should be able to read `web/src` quickly.

### B3. Run docs
Add `README.md` at the project root (Korean): what this is, prerequisites (uv, Node 20+), one-time setup (`uv sync`, `cd web && npm install && npm run build`, Claude credential: `ant auth login` or `ANTHROPIC_API_KEY` in `.env`), how to index the samples, `uv run rag serve`, dev mode, the CLI commands, and the data-licensing note for the LibreTexts sample (CC BY-SA 4.0 with §1.2 CC BY-NC-SA 4.0 → non-commercial, attribution; see `samples/libretexts-ch1/ATTRIBUTION.md`). Do not commit or mention the Korean note PDF as distributable.

### B verification (API budget: at most **4** more Claude calls via the web app)
- `uv run pytest -q` with API tests using FastAPI's `TestClient` and a fake generator (no network): SSE event order and format, upload → status → delete (with a tiny generated PDF), page endpoint path safety (unknown doc/page → 404), health never contains the key.
- `cd web && npm run build` (and `npm run type-check` or `vue-tsc --noEmit` if configured) — must pass with no errors.
- Start `uv run rag serve`, then exercise it with `curl`: `/api/health`, `/api/documents`, `/api/search?q=...`, and one `POST /api/ask` (i04, `image_mode: tool`) showing the raw SSE stream.
- Open the app in a headless browser if you have one available (e.g. Playwright) and save screenshots to `data/verification/screens/`: empty state, a streamed answer with footnotes and the source panel open, the lightbox, the debug tab. If no headless browser is available, say so — I will check the UI myself.

---

## Constraints
- Edit only inside the project root. Do not edit `docs/`, `samples/`, `eval/golden.jsonl`, or `.env`. Never read out, print or log the API key.
- Official `anthropic` Python SDK only (no raw HTTP to the API).
- Do not `git init` or commit.
- Stop any server you start before you finish.

## Done = report back with evidence in `data/verification/M3b-M4-report.md`
1. Part A: tests, the 5 `rag ask` runs with results vs the golden answers, total API calls used.
2. Part B: tests, web build output, curl outputs, screenshots (or why not).
3. Exact commands to run the demo from a fresh clone.
4. Anything you decided differently from this spec, and why.
