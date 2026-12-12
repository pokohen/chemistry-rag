# R4: bilingual retrieval with a Claude Sonnet 5.5 rerank

Implemented by Claude (Opus 5.5), reviewed by Codex (`docs/verification/R4-review.md`), review applied by Claude.

## Pipeline (`retrieval_mode: rerank`, now the default)
1. Claude Sonnet 5.5 (effort low) translates a Korean question into English — in parallel with the Korean keyword + vector search.
2. Keyword + vector search for the Korean and the English question (4 lists) → RRF → 30 candidates.
3. Sonnet 5.5 (effort low) scores each candidate 0–3 for how directly it answers; final order = score, then RRF; top 6 go to the answer.
4. Translation failure → Korean pool is still reranked; rerank failure or an unusable ranking (repeated ids, < 80% of candidates scored, refusal) → RRF order. Failures are listed in the report and such answers are not offered for duplicate reuse.

## Evaluation (`rag eval-retrieval`, server-equivalent index: 22 documents, 1,014 chunks)
Golden set: 35 answerable questions on LibreTexts ch1. Cross-language set: 10 draft Korean questions answered only in the English Environmental Chemistry book.

| Golden (35) | Recall@1 | @3 | @6 | MRR |
|---|---|---|---|---|
| basic | 0% | 20% | 46% | 0.14 |
| translate | 71% | 91% | 97% | 0.82 |
| **rerank (30 × 350 tokens)** | **94%** | **97%** | **100%** | **0.96** |
| rerank (20 × 250 tokens) | 91% | 97% | 97% | 0.94 |

| Cross-language (10) | Recall@1 | @6 | MRR |
|---|---|---|---|
| basic | 60% | 90% | 0.70 |
| translate | 100% | 100% | 1.00 |
| rerank (30 × 350) | 90% | 100% | 0.93 |
| rerank (20 × 250) | 80% | 100% | 0.90 |

Time: translation ~1.2 s (overlaps the Korean search), rerank ~2.8 s (p90 3.1 s) for 30 × 350, ~2.2 s for 20 × 250.
Cost per question (translate + rerank, Sonnet 5.5 prices): ~$0.038 for 30 × 350, ~$0.021 for 20 × 250.
Decision: default `rerank` with 30 × 350 for accuracy in the PoC; `rerank_candidates: 20` and `rerank_excerpt_tokens: 250` halve the cost for one question lost per set.

The basic mode scores far below the earlier evaluation (9% / 74%) because the index grew from 2 to 22 documents: the Korean chapter notes now compete with the LibreTexts chapter for the same Korean questions.

## End to end (UI, local server on the same index)
"산성비는 어떻게 만들어져?": top results became Environmental Chemistry §10.8, §5.6, §10.8, §10.9 (basic returned Korean notes ch.2/ch.6); status went "근거를 찾는 중 → 다시 정렬하는 중 → 답변 작성 중"; time to first token 6.2 s (about 3 s with basic).

## Codex review → applied
R4-01 legacy settings accepted (context only) · R4-02 cancellation checks per stage, SQLite read closed before the rerank call, per-call timeouts · R4-03 every fallback recorded, degraded answers not reused · R4-04 candidates sent as escaped `<candidate>` data, ranking validated · R4-05 eval mirrors the runtime fallback, errors per stage · R4-06 server defaults never overwrite the user's choices · R4-07 limits validated, CLI search in a read snapshot · R4-08 NFC Hangul check, identical translation not searched twice, shared report type · R4-09 measured (table above), excerpt length configurable · R4-10 tests for refusal, partial/duplicate rankings, cancellation, legacy settings, degraded reuse. 77 tests pass.
