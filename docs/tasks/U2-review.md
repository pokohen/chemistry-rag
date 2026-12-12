# Review request U2: sources merged into "관련 페이지" (report only)

Claude implemented this; review it and **do not change code**. Write findings to `docs/verification/U2-review.md`.

## Change (uncommitted; `git diff web/src`)
The right "출처" rail duplicated the related-pages list, so it was removed (`SourcesPanel.vue` deleted, column widened to 860px).
- `ResultList.vue`: props `listId`, `focused`; each result has id `result-<exchange>-<hitIndex>`; cited results show the cited sentences (`[n] …`); a "Claude가 본 페이지" line lists pages sent/viewed (opens the lightbox); the list auto-expands when the focused citation is beyond the first four.
- `App.vue`: a footnote click selects the answer, sets `focused`, waits a tick, scrolls to and focuses the matching result (same on all widths). The duplicate card still shows the original's related pages.
- `AnswerCard.vue`: the "출처 보기" rail button and `select` event removed; source chips still open the lightbox.
- `style.css`: rail styles removed; styles for the quotes, viewed chips, focused result.

## Check
Footnote → result mapping (`document_index` vs hit index; citations from the final turn after a tool call; duplicates), timing of expand + scroll (`nextTick` enough?), focus/scroll for keyboard and screen-reader users (tabindex on `li`, focus style, aria), the button containing block-level quote spans (valid HTML? click target), 400–1600px layout, anything left referring to the rail. Run `cd web && npm run type-check && npm run build` and `uv run pytest -q`; no Claude API calls.

## Output
`docs/verification/U2-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
