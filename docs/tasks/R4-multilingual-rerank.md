# Task R4: bilingual retrieval (Korean + English) with Sonnet 5.5 rerank

> Note: first written as a Codex task; the workflow changed before Codex started, so Claude implemented it and Codex reviewed it (see `R4-review.md`, `docs/verification/R4-report.md`).

Project root. Read `src/rag/retrieve.py`, `src/rag/generate.py` (`translate_query`, `answer_events`, `generate`), `src/rag/api.py` (`/api/ask`, `/api/search`), `src/rag/evaluate.py`, `config.yaml`, `web/src/` (AnswerCard, ResultList, SettingsPanel, api.ts).

## Why
Questions are Korean; two of the largest sources are English (LibreTexts ch1, Environmental Chemistry `Full.pdf`). Korean questions pull Korean notes to the top even when the answer is in an English book (e.g. "산성비는 어떻게 만들어져?"). Retrieval today: BM25 top 20 + vector top 20 → RRF → top 6. On the eval set, the expected page is first only 9% of the time (top 6: 74%).

## New retrieval pipeline (`retrieval_mode: rerank`)
1. **Translate** the question to English with `claude-sonnet-5-5`, `output_config={"effort": "low"}`, small `max_tokens` (~300), structured output `{english: str}` — a faithful English rendering of the question that keeps chemical terms and formulas (no answering). Start it in a thread **while** the Korean BM25/vector searches run, so it adds as little latency as possible. If the question is already English, skip the call.
2. **Retrieve with both** queries: BM25 + vector for the Korean question and for the English one (4 ranked lists, 20 each). Merge with RRF into a candidate pool of `rerank_candidates` (default 30), de-duplicated by chunk id.
3. **Rerank** the pool with `claude-sonnet-5-5`, effort `low`, structured output (`client.beta.messages.parse`, pydantic): input = the Korean question, its English rendering, and each candidate as `[id] <document name> p<pages> §<section>\n<text trimmed to ~350 tokens>`. Output = for each candidate id a relevance score 0–3 (3 = directly answers, 2 = closely related, 1 = background, 0 = unrelated). System prompt fixed and cached (`cache_control`); be explicit that the language of a candidate must not affect its score. Final order: score desc, then RRF rank; take `final_k` (6). Keep per-hit `rerank_score` and the original `rrf` ranks for the debug view.
4. Both Claude calls: `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. On any error or refusal in translation, continue with the Korean query only; on any error in rerank, fall back to the RRF order — never fail the answer. Log the exception (no question text in logs).
5. Report usage and timing of translation and rerank separately (new SSE event `retrieval` with `{mode, english, translate_ms, rerank_ms, usage}` before `hits`; add it to the `usage` payload too so the existing metrics line can show it).

Modes in `config.yaml` (default stays `basic` until the evaluation below decides): `retrieval_mode: basic | translate | rerank`, `rerank_candidates: 30`. `basic` = today's behaviour; `translate` = steps 1–2 without rerank; `rerank` = all steps. The existing `query_translate` (English keywords appended to BM25 only) is superseded: map `query_translate: on` to `translate` and remove the old keyword path. API body: `retrieval_mode` optional; CLI: `rag ask/search --retrieval basic|translate|rerank`. Settings panel in the web app: replace "질문 영어 변환" with a segmented control "검색 방식: 기본 / 번역 / 번역+재정렬" with a one-line caption each. While the rerank runs, the answer card status reads "검색 결과를 다시 정렬하는 중…". Related pages show "재정렬 n위 · 키워드 n위 · 의미 n위" in the breadcrumb, and the debug disclosure includes the English query and the rerank scores. The R03 duplicate settings (`AnswerSettings`) must include `retrieval_mode` instead of `translate`.

## Evaluation (decides the default)
Use the server-equivalent index at `data/rebuild/new` (22 documents, 1,014 chunks; run from that directory, its `config.yaml` and `data/rag.db`). Extend `rag eval --no-answer` to accept `--retrieval-modes basic,translate,rerank` and report per mode: Recall@1/3/6 and MRR on the golden set (expected pages are LibreTexts ch1, now document 23 — match by file name), plus mean/p90 retrieval time and Claude usage/cost of translation+rerank.
Add a small **cross-language set** `eval/golden_crosslang.jsonl` (10 items, marked draft): Korean questions whose answer is only in `Full.pdf` (Environmental Chemistry), e.g. acid rain, PFAS, greenhouse effect, natural water pH, smog, carbonate equilibria, ozone; expected source = the section/pages you verify in `data/rebuild/new/data/debug/3/`. Report the same metrics on it.
Budget: at most ~60 questions × 3 modes; translation+rerank calls only (no answer generation). Stop and report if the running cost passes $5.
Then run **2** full `rag ask` answers per mode (basic vs rerank) on one cross-language question and one golden question to show the end-to-end effect and first-token time.

## Tests (no network)
Pool merging and de-duplication from 4 lists; rerank ordering with ties and fallback to RRF on error; translation skipped for English questions; mode mapping from `query_translate`; SSE `retrieval` event order; duplicate settings include the mode; prompt assembly trims candidates and keeps ids.

## Output
`docs/verification/R4-report.md` with the metric tables per mode (golden and cross-language), time and cost per question, the end-to-end examples, and a recommendation for the default mode. Do not commit; stop any server you start. Edit only inside the project (not `.env`, `samples/`, `docs/SPEC.md`, `docs/site/`). Do not modify `data/rebuild/new/data/rag.db` contents other than reading.
