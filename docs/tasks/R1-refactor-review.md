# Task R1: refactoring review (report only, no code changes)

Project root (you built M1–M6 here). The code grew over six milestones in one day; review it for refactoring opportunities and write a prioritized report. **Do not change any code** in this task — I will decide what to apply.

## Scope
`src/rag/` (api.py, generate.py, retrieve.py, ingest.py, chunking.py, cleanup.py, verify.py, evaluate.py, eval_report.py, cli.py, config.py, db.py, embed.py, loaders/), `web/src/` (App.vue, AnswerVerification.vue, api.ts, style.css), `tests/`, `eval/make_examples_pdf.py`, `pyproject.toml`, `config.yaml`. Skip `docs/`, `data/`, `samples/`.

## Look for
1. **Structure:** files or functions that do too much (e.g. `create_app` holding every route, `generate()` length, `App.vue` size), duplicated logic between modules (citation offset/marker logic in Python, Vue and `make_examples_pdf.py`; usage/cost math in evaluate vs eval_report vs the PDF script; image downscaling; NFC path handling), and dead code or unused config keys/options (e.g. legacy `images:` alias, Voyage leftovers, unused CLI flags).
2. **Correctness risks hidden by structure:** shared mutable state across threads (indexing worker, SharedEmbedder, SQLite connections), error handling that swallows exceptions, places where the API and CLI can drift apart.
3. **Types and interfaces:** untyped dicts passed between layers that would be clearer as dataclasses/TypedDicts (hits, citations, usage, SSE events), and the TS types in `api.ts` vs what the API actually returns.
4. **Tests:** important paths without tests, slow or brittle tests, fixtures that could be shared.
5. **Frontend:** component split candidates for `App.vue` (sidebar, chat, sources, debug, lightbox), CSS that is repeated or unused, state that could be a composable.
6. **Performance at the current scale** (22 docs, 1,076 chunks, t4g.medium): only things that matter now (e.g. `/api/documents` running one query per document, re-reading page PNGs).

## Output: `docs/verification/R1-refactor-review.md`
- A short summary (5 lines).
- A table of findings: id, area, file:line, problem (one sentence), proposed change (one sentence), **benefit**, **risk**, effort (S/M/L), and priority (P1 = do now, P2 = soon, P3 = only if the code keeps growing).
- For each P1, a concrete plan: steps, which tests protect it, and what to verify after.
- A list of things you considered and decided are fine as they are (so I know they were checked).
Keep it evidence-based: cite file:line for every finding; no generic advice.

## Constraints
Read-only review: no edits outside the report file, no commits, no server runs, no API calls. You may run `uv run pytest -q`, `npm run type-check`, and static tools that need no network (e.g. `uv run python -m compileall`, `npx vue-tsc --noEmit`) to support findings.
