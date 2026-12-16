# L1 review: site lock when the daily budget is spent (report only)

Review the uncommitted changes (`git diff`, plus new `src/rag/lock.py` and `tests/test_lock.py`)
for bugs and bypasses. Do NOT edit source files, commit, or deploy. Write
`docs/verification/L1-review.md` (ranked findings with file:line, scenario, suggested fix). Keep it short.

The site is public without a login. Requested: once about $10 is spent in a day, the whole
site is forced shut and only the admin ID/password (HTTP Basic) gets in. Decisions: it reopens
by itself when the Korean day changes; the admin may keep asking past the limit; /api/health stays open.

Look especially at: ways around the lock, requests already streaming when it locks, spend that
never reaches the limit while questions are refused (`admit` reservations), day change, streaming and
disconnect behaviour through the middleware, CORS, cost of the per-request log read, and whether
the Vue app behaves when a fetch gets the 401.
