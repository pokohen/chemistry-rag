# U1 search UI verification

## Changes

- Replaced the three-column chat with a search landing page and a results view. The results use a sticky search bar, chronological exchanges, and a fixed follow-up input with a streaming stop control.
- Added a collapsible answer card with inline citations, a scrollable row of citation thumbnails, verification, and usage metrics. The expansion state is stored per exchange. At widths of 1200px and above, footnotes select and focus the corresponding card in the source rail. At narrower widths, they open the page lightbox.
- Added related-page results with rank breadcrumbs, highlighted query terms, page thumbnails, and citation labels based on the retrieved chunk index. Four results are shown initially. The debug disclosure shows per-exchange usage and verification JSON.
- Reused the document panel, settings, source cards, verification, and page lightbox. The document count comes from the local index, which had 2 documents during verification. The document drawer becomes a bottom sheet on phones, and both overlays use modal keyboard navigation.
- Duplicate exchanges show the original related pages. The existing force path remains available from **다시 묻기**.

## Verification

- `npm run type-check` and `npm run build` passed. `git diff --check` passed.
- The final `uv run pytest -q` passed with 60 tests and 5 SWIG deprecation warnings. An earlier run during concurrent chunking work failed `test_table_of_contents_does_not_swallow_the_sections`. The final run passed that test.
- Ego Browser exercised the compiled app against `uv run rag serve --port 8010`. I submitted the same question in two fresh sessions to check live streaming and then verify the revised chip layout. I reused the second answer’s recorded SSE for the final screenshots after the last CSS changes. Exact repeats in the same conversation went through the real server duplicate path and showed zero tokens. The forced request flags and the stop notice were checked with an intercepted request before it could reach Claude.
- Checked for horizontal page overflow at 400, 700, 1280, and 1600px. Verified footnote routing, source-chip and result lightboxes, answer and result expansion, debug JSON, duplicate navigation and history, new-conversation reset, drawer focus wrapping and return, and modal dismissal by Escape, backdrop, and close button. I left the local index intact, so verification did not exercise a live upload or deletion.
- The verification server and browser task space were closed. No commit was created.

## Screenshots

| Screen | Screenshot |
| --- | --- |
| Desktop landing | [U1-landing-1280.png](screens/U1-landing-1280.png) |
| Mobile landing | [U1-landing-400.png](screens/U1-landing-400.png) |
| Streaming and stop control | [U1-streaming.png](screens/U1-streaming.png) |
| Results with answer and source chips | [U1-results.png](screens/U1-results.png) |
| Expanded answer | [U1-expanded-answer.png](screens/U1-expanded-answer.png) |
| Related pages | [U1-related-pages.png](screens/U1-related-pages.png) |
| Documents drawer | [U1-documents.png](screens/U1-documents.png) |
| Settings popover | [U1-settings.png](screens/U1-settings.png) |
| Duplicate card and original related pages | [U1-duplicate.png](screens/U1-duplicate.png) |
| Mobile results | [U1-results-400.png](screens/U1-results-400.png) |
