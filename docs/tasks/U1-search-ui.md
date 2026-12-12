# Task U1: search-first UI with an AI answer card ("AI overview" layout)

Project root. Read `web/src/` first: `App.vue` (chat flow), `LibraryPanel.vue`, `SettingsPanel.vue`, `SourcesPanel.vue`, `PageLightbox.vue`, `AnswerVerification.vue`, `citations.ts`, `useDocuments.ts`, `exchange.ts`, `api.ts`, `style.css`. The backend API does not change.

## Goal
Turn the three-column chat app into a **search-first** page, the pattern modern search engines use for AI answers: one search box, an AI answer card on top of the results, and the retrieved pages listed below like search results. Keep our own identity: the "문서 탐구실" name and mark, the existing green accent, white ground. **Do not copy Google or Gemini branding**: no Google logo or its four-colour palette, no Gemini sparkle icon or blue-purple gradients, no "Google"/"Gemini" wording.

## Screens
### 1. Landing (no conversation yet)
- Centered column: the brand mark + "문서 탐구실" large, one line under it ("교재 PDF에서 찾아 근거와 함께 답해요"), then a **large pill-shaped search box** (≥56px tall, search icon left, submit button right, Enter submits, Shift+Enter newline not needed here — single line, but allow long text to wrap inside up to 3 lines).
- Under the box: the 4 example questions as **chips** (wrapping row).
- Top-right of the page: a "문서 21" button that opens the **documents drawer** (right side sheet on desktop, bottom sheet on phones) containing the current `LibraryPanel` (upload + accordion list), and a "설정" button that opens a small popover/sheet with the current `SettingsPanel` controls. Both close with Esc, a close button, and a click on the backdrop; focus is trapped while open and returns to the button.

### 2. Results (after the first question)
- **Sticky top bar**: brand (small, click = new conversation), the search pill (shows the latest question, editable — submitting it asks a new question in the same session), "문서", "설정", and "새 대화" buttons.
- **Main column (max ~760px, left-aligned on wide screens like search results)**, newest exchange at the bottom, each exchange as:
  1. The question as a heading.
  2. **AI answer card** (rounded, subtle tinted background, our green): header row "§ 문서 기반 답변 · Claude" and, while streaming, an animated status line ("문서에서 근거를 찾는 중…", "p73 페이지를 보는 중…"). The answer text with the existing clickable footnotes `[1]`. **Collapsed to about 9 lines** with a fade and a "더 보기" button once the answer is longer; expanded state is remembered per exchange. Under the text: a row of **source chips** (one per citation: small page thumbnail + "LibreTexts 1장 p47"; click → the lightbox), the verification chip (existing `AnswerVerification`), and the small metrics line. Refusal/error notices stay inline in the card.
  3. **"관련 페이지"** list below the card: the retrieved hits rendered like search results — title (document display name, e.g. "유기화학 1장 구조와결합"), a breadcrumb line ("p47–48 · §1.6 · 키워드 3위 · 의미 1위"), a 2–3 line snippet with the question's terms **bold**, and a page thumbnail on the right. Hits that the answer cited get a small "답변에 인용됨 [2]" tag. Click a result → lightbox of that page. Show the first 4, then "관련 페이지 더 보기".
  4. A "디버그" disclosure at the end of the exchange with the raw usage/verification JSON (what the debug tab shows today).
  - Duplicate reuse: instead of a new answer card show the compact card "앞에서 같은 질문에 답했어요 · 토큰 0" with "이전 답변 보기" (scroll + highlight) and "다시 묻기", and list the original answer's 관련 페이지.
- **Follow-up box** fixed at the bottom of the main column: "이어서 질문하기" pill input (the session history works as today). The stop button replaces submit while streaming.
- **Right rail on wide screens (≥1200px)**: "출처" — the citation cards of the selected/latest answer (today's `SourcesPanel` sources tab). Clicking a footnote highlights its card here; on narrower screens, a footnote click opens the lightbox directly instead.

## Keep everything that works today
Streaming, footnotes, verification, duplicate reuse + 다시 묻기, history sent with each question, stop/abort, page lightbox, upload with progress, document accordion (가나다순), settings, new conversation, health indicator. Reuse the existing components where they fit (move markup, don't duplicate logic); split `App.vue` further if it grows (e.g. `SearchBox.vue`, `AnswerCard.vue`, `ResultList.vue`, `Drawer.vue`).

## Quality bar
- Works at 400px, ~700px (beside a chat), 1280px and 1600px with no horizontal page scroll; tap targets ≥44px; visible focus; `prefers-reduced-motion` turns off the streaming shimmer and transitions.
- Korean UI copy, sentence case, no emoji icons (simple inline SVG or the existing § mark).
- Light theme only is fine, but use CSS variables so a dark theme can be added later.
- `npm run type-check` and `npm run build` pass; `uv run pytest -q` still passes (no backend change expected).

## Verify and report (no Claude API calls needed for most of it)
Use a headless/automation browser if available against `uv run rag serve --port 8010` (local index) with **at most 3 real questions** (Claude calls) in total; use the duplicate path (free) for the rest. Save screenshots to `docs/verification/screens/U1-*.png`: landing (1280 and 400), results with a streamed answer and source chips, expanded answer, 관련 페이지 list, documents drawer, settings popover, a duplicate card, 400px results. Write `docs/verification/U1-report.md` with what changed, the screenshots, and anything you decided differently. Stop the server you started. Do not commit.

## Constraints
Edit only `web/` (and the report/screenshots). Do not touch `src/`, `tests/`, `config.yaml`, `data/`, `.env`, `docs/site/`. Another change to `src/rag/` (chunking) is being made at the same time; if `uv run pytest` fails for reasons outside `web/`, note it and continue.
