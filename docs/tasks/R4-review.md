# Review request R4: bilingual retrieval + Sonnet 5.5 rerank (report only)

Claude implemented this change; please **review it, do not change any code**. Write the findings to `docs/verification/R4-review.md`.

## What changed (uncommitted working tree; `git diff` + new files)
- `src/rag/retrieve.py`: retrieval split into `ranked_lists` (BM25 + vector for one query), `fuse` (RRF over any number of lists; best keyword/vector rank per chunk; `rrf_rank`) and `retrieve(question, english="", limit=None)`. `Hit` gained `rrf_rank`, `rerank_score`, `rerank_rank`.
- `src/rag/rerank.py` (new): `translate` (Sonnet 5.5, effort low, structured output), `rerank` (Sonnet 5.5, low, 0–3 score per candidate, structured output), `order_by_scores`, `bilingual_retrieve` (translation runs in a thread while the Korean query is searched; falls back to plain hybrid on any Claude error; returns a report with timings/usage).
- `src/rag/generate.py`: `answer_events` emits `retrieval` events (running/done) for non-basic modes and adds the report to the `usage` event; the old `translate_query` (Haiku keywords) is removed.
- `src/rag/config.py`, `config.yaml`: `retrieval_mode: basic|translate|rerank`, `rerank_candidates`; legacy `query_translate: on` maps to `translate`.
- `src/rag/api.py`: `AnswerSettings.translate` → `retrieval_mode` (duplicate reuse compares it); `AskBody.retrieval_mode` (old `translate` still accepted); `/api/health` returns `defaults` so the web app starts from `config.yaml`.
- `src/rag/cli.py`: `--retrieval` for `ask`/`search`; new `eval-retrieval` command (`src/rag/eval_retrieval.py`) comparing the three modes on `eval/golden.jsonl` + new `eval/golden_crosslang.jsonl` (10 draft Korean questions answered only in the English Environmental Chemistry book).
- `web/src`: settings segmented control "검색 방식", retrieval status text in the answer card, "재정렬 n위" in related pages, `retrieval` SSE event, defaults from `/api/health`.
- Tests: `tests/test_rerank.py` (new), updated `tests/test_api.py`.

## Please check
1. Correctness: RRF fusion and rank bookkeeping across 4 lists; tie handling and missing ids in `order_by_scores`; English detection; fallbacks (translate fail, rerank fail, refusal, empty index); thread use with the SQLite connection (translation thread must not touch it); cancellation; `final_k` vs `rerank_candidates`.
2. Prompt/API use: structured output with `client.beta.messages.parse`, `fallbacks="default"` with the beta, caching of the system prompts, token budget of 30 candidates × ~350 tokens (measured ~16k input tokens/rerank — is `trim` reasonable; would fewer candidates or shorter excerpts be better?), prompt injection risk from document text inside the rerank prompt.
3. Contract drift: Python events vs `web/src/api.ts` types; duplicate settings; CLI vs API option handling; evaluation `rank_result` reuse for the cross-language set (expected pages listed per page).
4. UI: settings/state defaults from `/api/health` overriding user changes, status text, breadcrumb.
5. Tests: missing cases, brittle assertions.

You may run `uv run pytest -q`, `cd web && npm run type-check && npm run build`. **Do not run anything that calls the Claude API** (no `rag ask`, `rag eval-retrieval`, live server questions).

## Output format
`docs/verification/R4-review.md`: a findings table (id, severity P1/P2/P3, file:line, problem, suggested fix), then "checked and fine". Evidence-based, cite lines. No code edits, no commits.
