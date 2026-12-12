# Review request R6: chunking fixes found while adding two full textbooks (report only)

Claude implemented this; review it and **do not change code**. Write findings to `docs/verification/R6-review.md`.

## Change (uncommitted; `git diff src/rag/chunking.py src/rag/cleanup.py tests/test_chunking.py .gitignore` and `samples/libretexts-full/ATTRIBUTION.md`)
Two LibreTexts books were added (Morsch *Organic Chemistry I*, 688 pages, body headings only; Vollhardt & Schore Textmap, 1,560 pages, section footers).
- `chunking.py`: a heading whose chapter is more than 2 chapters ahead of the current section (e.g. "5.1" then "24.7") is treated as text — a cross-reference had frozen Morsch at 24.7 and dropped 82 later sections.
- `cleanup.py`: the LibreTexts license note is also removed when it wraps after "and/or" ("…authored, remixed, and/or\ncurated by LibreTexts."); 78 Vollhardt chunks still carried it.
- Tests for both; `.gitignore` keeps the full-book PDFs out of Git.

## Check
False positives/negatives of the +2 chapter rule (books that start at chapter 0, skip chapters, appendices "A.1", chapters with no body headings), interaction with the contents detection and the "never backwards" rule, and whether the license regex can now eat real text (it is non-greedy within 600 chars after "This page titled"). Run `uv run pytest -q`; no Claude API calls; do not touch `data/`.

## Output
`docs/verification/R6-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
