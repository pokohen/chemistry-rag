# U2 review

| ID | Severity | File:line | Problem | Fix |
|---|---|---|---|---|
| U2-1 | Medium | web/src/App.vue:148–156, web/src/ResultList.vue:64–67,105 | Confirmed in Chrome. Follow [1] to hit six, collapse, then press Enter on [1] again. Four rows remain and focus stays on the link. Vue batches the reset and reassignment, so the watcher sees the same number and the target is absent. | Pass a navigation counter that changes on every activation and watch it to expand before the DOM lookup. Test repeated activation after collapse. |
| U2-2 | Medium | web/src/ResultList.vue:50–51,83–99, src/rag/generate.py:200–209 | Clicking a quote on a multi-page hit opens the first page even when the citation chip opens a later viewed page. For pages 5–6 with page 6 viewed, the quote opens 5 and the chip opens 6. | Use the citation's page for cited rows, keeping the current fallback for uncited hits. |
| U2-3 | Medium | web/src/style.css:239–240 | An unbroken document name in the new viewed chip can widen the entire page. Replacing the chip text with 100 ASCII letters in Chrome increased document width from 400 to 782 px. | Give the chip max-width: 100%, min-width: 0 and overflow-wrap: anywhere. |
| U2-4 | Low | web/src/ResultList.vue:81–102 | Focus lands on an unnamed list item. The next button's accessible name includes the ranks, snippet and every quotation, making it hard to identify the destination quickly. | Associate the item and button with a unique title and page via aria-labelledby. Keep the evidence available as descriptive text. |
| U2-5 | Low | web/src/style.css:120–134 | Unused rail selectors remain, including .source-card, .source-empty, .thumbnail and .viewed-page. | Remove unused selectors and review the global blockquote rule separately because Markdown also renders blockquotes. |

## Checked and fine

- The backend sends documents in hit order, validates zero-based indices and groups repeated quotes by index and text. Tool turns retain that order. App clears earlier text on a new turn and the server emits final-turn citations. Duplicate cards reuse the original evidence with distinct exchange IDs. Duplicate handling was checked in source.
- In Chrome with mocked streaming responses, Enter on [1] after a tool turn expanded the list and focused result-1-5 at y=315 in an 800 px viewport. One nextTick suffices when the prop changes. Tab reached the row button. The negative tabindex, visible focus outline, named section and aria-expanded are appropriate. No screen reader session was run.
- CSS display:block preserves the span's phrasing semantics. The quote is part of the row button with no nested controls. Viewed chips and answer chips independently open the lightbox. No live rail component or select event remains.
- Ordinary labels produced no horizontal document overflow at 400, 600, 768, 1100, 1200 and 1600 px. Rows reached the 860 px cap.
- npm run type-check and npm run build passed in web. uv run pytest -q passed 84 tests with five SWIG deprecation warnings. No Claude API calls.
