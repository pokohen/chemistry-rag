# Review request E1: answer graph with evaluation/retry, question log (report only)

Claude implemented this (commit at HEAD, not deployed). Review it and **do not change code**. Write findings to `docs/verification/E1-review.md`.

## Change
- `src/rag/graph.py` (new): the answer pipeline as a LangGraph graph — retrieve → answer → evaluate → retry → answer … → finish. Events stream through `get_stream_writer` / `stream_mode="custom"`. Retrieval fetches `final_k + 4` hits once; attempt 1 answers from the first `final_k`, a retry from all of them. Retry when an evaluated claim is `unsupported` or completeness ≤ 2, at most `config.max_retries` (default 1). Usage/done (or the buffered error/refusal) are sent once by `finish`, with summed tokens, per-stage usage, `cost_usd`, `attempts`, `evaluations`.
- `src/rag/generate.py`: verification moved out; `generate()` takes `feedback` and yields an internal `_answer` event; `answer_events()` delegates to the graph.
- `src/rag/verify.py`: structured output adds `scores` (relevance/completeness/clarity, 1–5) and `comment`; `groundedness` computed.
- `src/rag/db.py`: `check_same_thread=False` (graph nodes run on worker threads).
- `src/rag/qalog.py` (new) + `src/rag/api.py`: one row per `/api/ask` in `data/logs.db` (status, answer, cost, latency, evaluations, sources); Korean-day `daily_budget_usd` check before answering; `GET /api/logs`, `/api/logs/summary`, `/api/logs/{id}`.
- `src/rag/pricing.py` (new), `evaluate.py`, `cli.py`: shared prices; evaluator keeps only the final attempt's text.
- Web: `attempt` event handling (`App.vue`, `exchange.ts`), retry status and earlier attempts (`AnswerCard.vue`), scores (`AnswerVerification.vue`), history panel (`LogPanel.vue`, `OverlayPanel.vue`, `style.css`), setting renamed to 답변 평가.

## Check
Correctness of the graph routing (cancel at every step, error/refusal, verify off, verification failure, max_retries 0/1/2), streaming order compared to before, thread safety of the shared SQLite connection and the embedder lock, cost accounting (every stage and attempt counted once; cancelled requests), budget race (two concurrent questions near the limit), log writes never breaking an answer, Korean day boundaries, prompt-injection exposure of the retry feedback (claims come from model output), API input validation, the history panel (keyboard, screen reader, narrow screens, long answers, markdown rendering safety), and anything the old verify-inside-generate path left behind. Run `uv run pytest -q` and `cd web && npm run type-check && npm run build`; no Claude API calls.

## Output
`docs/verification/E1-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
