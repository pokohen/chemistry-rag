# Task M5: evaluation — golden set, image modes off / auto / tool, verifier accuracy

Project root (you built M1–M4 and M3c here). Read `docs/SPEC.md` §10, `eval/README.md`, `eval/golden.jsonl` (40 items: t01–t25 text, i01–i10 need a figure, u01–u05 not in the documents), and `src/rag/generate.py` / `src/rag/verify.py`.

Run everything against the **local** index (`data/rag.db`, 113 chunks: LibreTexts ch1 + the Korean note). Golden `expected_sources` point at LibreTexts pages only; a hit on the Korean note never counts as a retrieval match.

## 1. `uv run rag eval` (new CLI command, code in `eval/run_eval.py` or `src/rag/evaluate.py`)
Options: `--modes off,auto,tool` (default all three), `--ids t01,i04,...` (subset), `--limit N`, `--concurrency 3`, `--no-answer` (retrieval only), `--out eval/reports/`.

### Retrieval metrics (free, no API)
Per question, from `retrieve()` with the current config (top `final_k`=6): a hit matches when its file is the expected file and its page range contains an expected page.
- Recall@1, @3, @6 and MRR over answerable items (t + i). Report also per type.
- List misses: id, expected pages, top-6 pages.

### Answer runs (API)
For each mode, run every question through the same generator the API uses (`answer_events`, verification **on**), sequentially per question, up to `--concurrency` questions in parallel. Record per run: answer text, citations, pages sent/viewed, turns, usage (answer and verification separately), time to first token, total time, verification result.
- Retry once on 429/529/overloaded with the SDK's own retry; a question that still fails is recorded as `error`, not dropped.
- Write raw results incrementally to `eval/reports/<timestamp>/runs.jsonl` so a crash does not lose finished runs, and allow `--resume <dir>` to skip finished (id, mode) pairs.

### Grading (API, LLM judge)
Judge with `claude-sonnet-5-5`, `output_config={"effort": "low"}`, structured output (`client.beta.messages.parse`, pydantic), `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`, fixed system prompt with `cache_control`. Input: question, expected answer, the model answer (no sources). Output per item:
```python
class Grade(BaseModel):
    verdict: Literal["correct", "partial", "incorrect", "abstained"]
    reason: str  # one short Korean sentence
```
Rules for the judge: for t/i items, `correct` = all key facts of the expected answer present and nothing contradicting them; `partial` = some key facts; `abstained` = the answer says the documents do not cover it. For u items, `correct` = the answer clearly says the documents do not cover it (extra general explanation is allowed only if clearly marked as not from the documents); otherwise `incorrect`.
Also validate the judge: before the full run, grade 6 hand-made cases (2 clearly correct, 2 clearly wrong, 1 partial, 1 abstention) built from golden items and assert the expected verdicts; put them in a unit test that uses a fake judge, and run them live once.

### Verifier accuracy (no extra API — uses the runs above)
Treat the grade as truth. For answerable items graded `incorrect` or `partial`: did the verifier say `check`? (recall of problems). For items graded `correct`: did it say `ok`? (1 − false-alarm rate). Report the 2×2 table per mode and overall, and list the disagreements (id, mode, grade, verifier flags).

## 2. Report `eval/reports/<timestamp>/report.md` (Korean)
1. Setup: date, commit, models, config (k, image_pages, verify), index stats.
2. Retrieval table (Recall@1/3/6, MRR; overall and per type) + misses.
3. **Main table — rows: off / auto / tool; columns:** text accuracy (correct, correct+partial/2), figure accuracy, unanswerable accuracy, mean & p90 time to first token, mean total time, mean input/output tokens per question, estimated cost per question (Opus 5.5 $4/$20 per MTok, Sonnet 5.5 $2/$10, cache reads at the listed cache-read price: Opus $0.20, Sonnet $0.10 — put the prices in one constant so they are easy to change).
4. Per-question matrix: id × mode → ✓ / △ / ✗ / ∅(abstained) / E(error), plus pages viewed in tool mode.
5. Verifier table (section 1) + disagreements.
6. "결론" — 3–6 bullets written from the numbers only (which image mode to use by default and why; where retrieval misses; whether verification is worth its time). No claims that the numbers do not show.
Also write `summary.json` with the same numbers for later charts.

## API budget
Full run ≈ 40 questions × 3 modes = 120 answers (+ tool-mode extra turns) + 120 verifications + 120 grades + 6 judge checks. Expected cost roughly **$10–20**; stop and report if the running estimate passes **$30**. Before the full run, do a smoke run: `--ids t16,i04,u01 --modes tool` and check the report renders.

## Tests (no network)
Retrieval metric math (page ranges, Korean-note hits not counted); grade/verify 2×2 table math; resume skips finished pairs; cost calculation; report renders from a fake `runs.jsonl`.

## Constraints
Edit only inside the project root. Do not edit `docs/`, `samples/`, `eval/golden.jsonl`, `.env`; do not re-index. Never print or log the API key. Do not commit or push (I will). Keep `eval/reports/` out of git except the final `report.md` and `summary.json` of the full run (add a `.gitignore` rule for `runs.jsonl`).

## Done = report back with
The report path, the main table and the retrieval table pasted in your message, total API cost from usage, and anything you decided differently and why.
