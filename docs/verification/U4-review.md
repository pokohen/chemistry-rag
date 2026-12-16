# U4 review

Static review of the uncommitted web/src diff. No browser or screen-reader retest.

1. **Medium — Follow-ups can start partway down the rail** (`web/src/App.vue:277–279`). Scroll an older answer’s rail to the bottom, then submit a follow-up. The fixed aside survives while its children change. In a short window even the skeleton overflows, so the old scroll offset can hide the new question and first hits. Key the aside by railEntry.id or reset its scroll position on selection change before citation scrolling.
2. **Medium — A retry can inherit a folded answer** (`web/src/AnswerCard.vue:17`, `web/src/App.vue:161–169`). Fold a long draft, then receive attempt and replacement text in one stream chunk. Vue batches both writes, so the empty-answer watcher misses the reset and the new long answer stays folded. Reset expanded on a change to entry.previous?.length.
3. **Low — Interrupted searches report zero matches** (`web/src/App.vue:63–64,294`). Stop or fail before hits and the rail says no pages were found. An explicit empty hits event also leaves the skeleton running until generation ends. Track receipt of hits separately and show an interrupted or unavailable state for a notice before results.
4. **Low — Search status can go unannounced** (`web/src/App.vue:282–286`). The populated status mounts inside a busy region and disappears when results replace it. Assistive technology can defer the announcement until the text is gone. Keep a persistent status outside the busy subtree and update it on search start and completion.

## Remediation (Claude)

All four fixed, then checked in a browser with mocked answer streams:

1. The rail is keyed by the answer, so a follow-up starts at the top (was scrolled 326px, now 0).
2. The fold resets when an attempt is added, also when the retry and its text arrive in one chunk.
3. `searched` records that the hits event arrived: a stopped search and an empty result say different things, and an empty result ends the skeleton.
4. The status line is a persistent region outside the rail. Not tested with a real screen reader.

Also checked: 1199px (inline list) and 1200px (rail), no overflow or overlap, no JS errors. 119 Python tests pass.
