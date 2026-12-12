# R7 review — LibreTexts URL footers

## Findings

| ID | Severity | File:line | Problem | Fix |
|---|---|---|---|---|
| R7-1 | High | src/rag/loaders/pdf.py:112–127, src/rag/ingest.py:68 | Morsch's last numeric footer is 11.12.6 on PDF page 668. The map ends there, so ingestion drops pages 669–671 with footers 11.S.1–3. These contain the chapter summary, including E2 and kinetic isotope effects. Only interior summaries inherit a section. | Extend the range through contiguous same-chapter S/MM footers following the last numeric page. Test that 669–671 inherit 11.12 and that the index starting at 672 and licensing pages starting at 685 remain excluded. |
| R7-2 | Medium | src/rag/cleanup.py:38, src/rag/loaders/pdf.py:15 | Cleanup runs on every document. A standalone numbered reference such as `2 https://bio.libretexts.org/@go/page/123456` disappears completely. The host wildcard also accepts `notlibretexts.org` and URLs containing the domain in a path. A dotted reference can count toward section detection. | Parse an exact LibreTexts domain or subdomain and require footer evidence such as page position or a recurring layout, especially for bare numbers. Test reference lines alongside real bare-number footers. |
| R7-3 | Low | src/rag/cleanup.py:38, src/rag/loaders/pdf.py:15 | Six digits fit Morsch. A five-digit ID escapes both patterns and a seven-digit ID is accepted with its last digit left in the text. A glued list number and a longer ID can be indistinguishable in flat text. | Prefer the PDF link target or separate text spans to determine the ID boundary when available. Keep a tested six-digit fallback for Morsch. Greedy digit matching would swallow list numbers. |

## Checked and fine

- `uv run pytest -q` passed all 85 tests with five deprecation warnings. No embeddings or API calls.
- Morsch had 660 matching pages out of 688. All 661 raw page-ID digit runs were six digits. Sorted extraction here did not reproduce glued digits. The regression test preserves both `5.` in `/4740965.` and spaced `6.`. The pattern stops before glued letters. Ordinary prose before a URL prevents a match. The bio subdomain works.
- The existing threshold is at least three pages or half the document rounded down, whichever is larger. Morsch cleared it and mapped pages 12–668. Legacy footers take precedence on mixed pages. Section detection reads original pages. License cleanup runs first and the parenthesized footer pattern cannot consume a URL footer.
- Sorted extraction found zero new footer matches in all 19 Korean chapter PDFs, Environmental Chemistry (355 pages), Vollhardt (1,560 pages), and the chapter 1 sample. Environmental Chemistry and Vollhardt retained their legacy maps of 338 and 1,533 pages respectively. Korean notes had no footer map.
