# Task M3c: answer verification pass (Claude Sonnet 5.5, low effort)

Project root: the project root. You built M1–M4 here; read `src/rag/generate.py` (the A3 event generator), `src/rag/api.py` and `web/src/App.vue` first.

## Goal
After an answer finishes streaming, a second model call checks it and the UI shows the result under the answer. The answer itself is never changed — the check only labels it. It must not delay the streamed answer: it starts after the answer's `citations` event.

## Model call
- Official `anthropic` SDK, structured output with a pydantic model: `client.beta.messages.parse(..., output_format=Verification)`.
- `model="claude-sonnet-5-5"`, `output_config={"effort": "low"}` (set explicitly; Sonnet 5.5's default is `high`), `max_tokens=4000`, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. Leave `thinking` unset (adaptive). If the SDK rejects `fallbacks` together with `parse`, drop `fallbacks` and say so in the report.
- System prompt (fixed string, `cache_control` ephemeral) — in English, roughly: you are checking an answer produced by a retrieval system; split it into its factual claims; for each claim decide `supported` (a provided source states it), `unsupported` (no provided source states it), `sources_conflict` (two provided sources disagree on it), `knowledge_conflict` (a source states it, but it contradicts well-established chemistry); quote the source text you relied on; be conservative with `knowledge_conflict` and only use it when you are confident; ignore style, formatting and hedging sentences; the answer is in Korean and the sources may be English or Korean — write `reason` in Korean.
- User content: the question, the final answer text, and the sources: the same chunk texts that were sent to the answer model (with their titles), plus the page images that were sent or viewed in this answer (so figure-based claims can be checked; same downscaling helper).
- Schema:
  ```python
  class Claim(BaseModel):
      text: str            # the claim, short, in the answer's language
      verdict: Literal["supported", "unsupported", "sources_conflict", "knowledge_conflict"]
      reason: str          # one sentence, Korean
      sources: list[str]   # source titles relied on, e.g. "LibreTexts_… p72-73 §1.11"
  class Verification(BaseModel):
      overall: Literal["ok", "check"]   # "check" if any claim is not "supported"
      claims: list[Claim]
  ```
- If the answer is a refusal/abstention ("문서에 없다"), still run: the expected result is `ok` with zero or few claims.
- On `stop_reason == "refusal"` or any API error, emit a `verify` event with `status: "error"` and a short Korean message; never break the answer.

## Wiring
- Config `verify: on|off` (default `on`), CLI `rag ask --verify on|off`, API body field `verify`, and a toggle in the left settings panel ("답변 검증").
- Generator: after `citations`, if verify is on, emit `verify` with `{"status": "running"}`, then `{"status": "done", "overall", "claims", "elapsed", "usage"}` (or `status: "error"`), then `usage` and `done` as before. Keep the answer's own `usage` separate from the verification usage.
- CLI: print the verdict block after the footnotes: `검증: ✓ 모두 근거 확인 (n개 주장, 2.8s)` or `검증: ⚠ 1건 확인 필요` followed by the flagged claims with verdict, reason and sources.
- UI, under each answer (above the usage line):
  - running: a small chip "검증 중…" with a subtle spinner.
  - ok: green chip "✓ 근거 확인됨 · 주장 n개".
  - check: amber chip "⚠ 확인 필요 n건"; click expands a list of the flagged claims (verdict label in Korean: 근거 없음 / 출처끼리 다름 / 일반 지식과 다름, the reason, the sources). Supported claims are listed collapsed below ("근거 있는 주장 n개").
  - Debug tab: show the verification usage (tokens, elapsed) separately from the answer usage.
- Keep `web/src` small and readable; plain text rendering for claims (no v-html).

## Tests (no network)
Pydantic schema round-trip; generator event order with a fake verifier (`citations` → `verify running` → `verify done` → `usage` → `done`); verify off emits no `verify` events; verifier error yields `verify error` and the answer still completes; API SSE includes the verify events; prompt assembly includes the same sources and the sent/viewed page images.

## Live checks (API budget: at most **6** answer runs → 6 verifications; total 12 model calls)
Run with `--image-mode tool --verify on`: t16, t21, i04, u01. Then one **planted-error** case without spending an answer call: call the verifier directly on t16's sources with an answer where you change 109.5° to 120° → it must flag that claim (`unsupported` or `knowledge_conflict`). Report for each: verdict, flagged claims, verification elapsed time and tokens, and the answer's first-token time (to show the answer was not delayed).

Then `cd web && npm run build` must pass; start `uv run rag serve`, run i04 once in a headless browser if available and save `data/verification/screens/05-verify.png` showing the chip expanded (or say why not). Stop the server when done.

## Constraints
Edit only inside the project root; do not edit `docs/`, `samples/`, `eval/golden.jsonl`, `.env`. Never read out, print or log the API key. Do not `git init` or commit. Do not re-index.

## Done = `data/verification/M3c-report.md`
Tests, the live table above, build output, screenshot (or why not), and anything you decided differently and why.
