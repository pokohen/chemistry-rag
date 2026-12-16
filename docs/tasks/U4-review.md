# U4 review: answers open by default, skeleton rail, full-width layout (report only)

Review the uncommitted changes in `web/src/` (`git diff`) for bugs. Do NOT edit source
files, commit, or deploy. Write `docs/verification/U4-review.md` (ranked findings with
file:line, scenario, suggested fix), then finish. Keep it short; no style opinions.

Requested by the user:
1. Answers are always open; the reader folds a long one with a text button.
2. The related-pages rail is present from the start, with a skeleton while searching.
3. On wide screens (>=1200px) the rail is fixed and answers take all remaining width.
   Below that the layout stays as it was (related pages under the answer) at 100% width.

Already checked in a browser at 1440, 1000 and 400px: skeleton -> 6 results, rail stays
at the same top while scrolling, fold/unfold, no horizontal overflow, no JS errors.

Look especially at: stopped or failed questions before results arrive, duplicate-question
cards, retries (`attempt` events), follow-up questions while an older answer is selected
in the rail, footnote clicks on a folded answer, resizing across 1200px, short windows,
the `--header-height` observer, and accessibility (headings, aria-busy, status text).
