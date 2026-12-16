# L1 daily lock review

1. **High — accounting failures reopen access.** `src/rag/lock.py:54-56`, `src/rag/api.py:334-336,393-395`. A failed spend read admits public browsing and document deletion even after $10. If reads work but writes fail, paid answers lose their reservations without increasing spend. Return 503 to non-admins except health on read failure. Retain unresolved charges and suspend public admission until writes recover.
2. **High — missing configuration silently disables closure.** `src/rag/lock.py:26-31,59`, `tests/test_lock.py:55-62`. A blank deployment secret leaves documents and logs public all day and prevents admin override. Require a valid digest for budgeted production deployments, with explicit opt-out for local use.
3. **Medium — active streams survive closure.** `src/rag/lock.py:64-65`, `src/rag/api.py:370-379,392-409`. When one answer crosses $10, another admitted public stream keeps generating and delivering tokens. Signal same-day public producers on threshold commit, stop forwarding queued text and end SSE with a lock event. Preserve final accounting. The middleware passes receive/send through unchanged, preserving disconnect handling.
4. **Medium — temporary holds look like permanent closure.** `src/rag/api.py:170-177,342-346`. At $9.60 one $0.50 hold rejects another ask until settlement. A $0.05 result restores admission at $9.65, despite “try tomorrow.” Distinguish busy from spent and suggest retry. No persistent gap after normal release.
5. **Medium — Vue keeps polling after 401.** `web/src/useDocuments.ts:20-22,72-74`, `web/src/api.ts:174`. Ask surfaces the lock detail, but stale indexing state triggers another Basic challenge every 1.5 seconds and a generic error. Handle 401 centrally, pause polling and show a locked view with login/retry.
6. **Low — CORS misses challenges.** `src/rag/api.py:229-238`, `src/rag/lock.py:68`. Locked cross-origin preflights get 401 and browsers hide the response. Put CORS outside the lock and allow Authorization for intended clients. The Vite proxy uses same-origin requests.
7. **Low — repeated SQLite work.** `src/rag/qalog.py:39-45,73-78`. Each public asset or denied request opens SQLite, runs schema setup and sums today's rows. Initialize once and maintain a transactional day total if traffic warrants it.

All five lock tests passed. KST rollover uses request start day even for streams finishing after midnight (`src/rag/api.py:288-289,334`). Add a live midnight transition test alongside the previous-day fixture.

## Remediation (Claude)

1. Fixed: an unreadable log locks the site (the admin still gets in); a cost that could not be written is kept in memory and counts until restart.
2. Partly: startup warns and `/api/health` reports `budget_lock`, which the deploy check verifies. Local use stays possible without a login.
3. Not done: an answer already being written when the site locks is allowed to finish. Its cost is mostly spent, and each held at most one answer's cost.
4. Fixed: a full hold says "try again shortly", a spent budget says "tomorrow".
5. Fixed: document polling stops on 401 and shows the lock message. The browser's own prompt handles the login.
6. Not done: the deployed site and the Vite proxy are same-origin.
7. Not done: the check takes 0.35 ms with 100 questions in the log (measured on the Mac).

Midnight transition test added. 126 Python tests pass.
