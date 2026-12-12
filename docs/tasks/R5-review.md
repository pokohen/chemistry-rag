# Review request R5: display names for documents with generic file names (report only)

Claude implemented this; please review it and **do not change code**. Write findings to `docs/verification/R5-review.md`.

## Change (uncommitted; see `git diff`)
LibreTexts full-book downloads are all named `Full.pdf`, so two different books showed as "Full".
- `src/rag/retrieve.py`: `display_name(filename, title)` — the PDF metadata title when the file stem is generic (`GENERIC_NAME`), otherwise the prettified stem. `Hit.name` filled in `fuse`.
- `src/rag/generate.py`: document titles sent to Claude include `name (filename)` when they differ; citations and page_view events carry `name`; the `view_page` tool resolver accepts the file name or the display name.
- `src/rag/rerank.py`: rerank candidates use the display name.
- `src/rag/api.py`: `/api/documents` returns `name`.
- `web/src`: `label()` helper used for document list (also sorting), result titles, source chips, source rail, lightbox alt text.
- Test: `tests/test_retrieve.py::test_display_name_uses_the_pdf_title_only_for_generic_file_names`.

## Check
Correctness of the generic-name rule (false positives/negatives), ambiguity when two documents share a display name or file name (`view_page` resolution returns None on >1 match — is that handled well?), prompt/title consistency for citations and the view_page tool description, HTML escaping, frontend fallbacks when `name` is missing (older events, duplicates), sorting. Run `uv run pytest -q` and `cd web && npm run type-check && npm run build`; no Claude API calls.

## Output
`docs/verification/R5-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
