# Review request U3: related pages in the right rail (report only)

Claude implemented and deployed this (commit ea29f5d); review it and **do not change code**. Write findings to `docs/verification/U3-review.md`.

## Change
At ≥1200px the related pages move from under each answer into a sticky right rail (`App.vue`: `wide` via matchMedia, `railEntry` = selected answer or the last one; `ResultList.vue`: `variant` "rail" | "inline", id prefix `result-<variant>-<exchange>-<index>`, the rail shows every result; `style.css`: rail grid, sticky rail, compact chips, follow-up box narrowed to clear the rail). Below 1200px the list stays under each answer. Footnote clicks scroll to `result-rail-…` or `result-inline-…`.

## Check
Footnote navigation in both modes (including repeat clicks, a duplicate-answer card, and resizing across 1200px while a footnote is focused), which answer the rail shows during streaming of a new question and after "새 대화", rail scrolling vs page scrolling, the follow-up box width at 1200–1600px, keyboard/screen-reader behaviour of the rail (landmark, headings), and anything left from the old inline-only layout. Run `cd web && npm run type-check && npm run build` and `uv run pytest -q`; no Claude API calls.

## Output
`docs/verification/U3-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
