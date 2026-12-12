# Review request R7: LibreTexts URL footers (report only)

Claude implemented this; review it and **do not change code**. Write findings to `docs/verification/R7-review.md`.

## Change (uncommitted; `git diff src/rag tests`)
The Morsch book (`samples/libretexts-full/LibreTexts_Organic_Chemistry_I_Morsch.pdf`, not in Git) prints a footer on 660 of 688 pages:
`2.4.2                                https://chem.libretexts.org/@go/page/474096` (section 2.4, page 2), and on chapter-summary pages `2.S.1 …` / `2.MM.1 …`. Text extraction sometimes glues the next words onto the line (`…/474096Structure C makes…`, `…/474408 6. Resonance…`). These footers were left in 660 chunks and in citation quotes.
- `src/rag/cleanup.py`: `PAGE_URL_FOOTER` removes only the footer part (number + libretexts `@go/page/<6 digits>`), keeping glued words; called from `strip_boilerplate`.
- `src/rag/loaders/pdf.py`: `FOOTER_URL` lets `footer_sections` map pages to sections from these footers (same as the existing "219 (10.1.1)" footers); summary pages without a numeric footer inherit the previous section.
- Test: `tests/test_chunking.py::test_url_footers_are_removed_without_eating_glued_text_and_give_sections`.
Dry run: Morsch 924 chunks, 128 sections, 0 reversals, 1 URL left (in-body link); Vollhardt unchanged.

## Check
False positives (could a real sentence or a reference list line be eaten? page ids of other lengths? other LibreTexts hosts like `bio.libretexts.org`?), the glued-text cases (digits glued to the id, e.g. `/4740965.` — is the 6-digit assumption safe?), `footer_sections` threshold and summary pages, interplay with `PAGE_FOOTER` and the license-note removal, and whether the Korean notes / Environmental Chemistry are affected. Run `uv run pytest -q`; you may dry-run chunking on the PDFs (no embeddings, no Claude API calls).

## Output
`docs/verification/R7-review.md`: findings table (id, severity, file:line, problem, fix) + "checked and fine". No code edits, no commits.
