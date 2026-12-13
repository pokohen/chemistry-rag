# U3 review

Reviewed ea29f5d in local Chrome against the production build with mocked API responses, 12 results and footnote [1] targeting result 10. No Claude calls. Streaming transitions and screen-reader semantics were reviewed in source. No live screen reader was used.

| ID | Severity | File:line | Problem | Fix |
|---|---|---|---|---|
| U3-1 | Medium | web/src/App.vue:41,214–230, web/src/ResultList.vue:20,70–74 | Follow [1] at 1200px then shrink to 1199px. Focus falls to BODY and result 10 disappears because the new inline watcher skips the initial selection. In reverse, the highlighted rail row mounts offscreen with scrollTop 0 and focus again falls to BODY. | Run the expansion watcher immediately. Before switching layouts capture whether the active element belongs to the cited row. After nextTick reveal the replacement and restore focus to the corresponding item or button only when focus was there. |
| U3-2 | Medium | web/src/App.vue:164–166, web/src/style.css:19,237,248 | Clicking [1] at 1600×760 moved the page from 0 to 88px while the rail scrolled from 400 to 572px. Even with the rail already at 572px the page moved again from the top. scrollIntoView affects outer ancestors, shifting the answer out of reading position. | For wide mode scroll only the aside using row bounds relative to its visible area, allowing for the sticky heading. Keep centered page scrolling inline. |
| U3-3 | Low | web/src/App.vue:227, web/src/ResultList.vue:78–80, web/src/style.css:242 | The named aside contains a named region with the same label and an h3 that follows the last question h2 even when an earlier answer is selected. Before hits arrive or with zero hits the aside is an empty landmark. | Render the aside only with hits. Use one landmark labelled by a rail h2, make its inner wrapper neutral and update the sticky selector. Keep h3 under inline questions. |

## Checked and fine

- Enter on the same footnote twice focused the correct variant and index, including after collapsing inline results. Tab from the rail item reached its button. Description IDs match the variant prefix. The rail shows all results without the inline toggle.
- A duplicate had separate inline IDs and reused the original hits in the rail. 이전 답변 보기 focused answer 1, restored its rail question and allowed citation navigation.
- Submission selects the new exchange immediately, clearing old content until hits arrive. An older citation selected midstream retains selection because later events update only the pending exchange. 새 대화 removes the rail and resets selection. Late events are guarded by controller identity.
- Wheel scrolling over the rail moved it 400px with page scroll unchanged. The programmatic jump is covered by U3-2.
- At viewport widths 1200, 1250, 1300, 1400 and 1600px, both answer and follow-up measured 650, 695, 740, 760 and 760px respectively. The 400px rail retained its 30px gap.
- Web type-check and build passed. uv run pytest -q passed 86 tests with five deprecation warnings.
