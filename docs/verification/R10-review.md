# R10 review — BGE-M3 reranking

## High

1. **Indexing retains an entire PDF’s token vectors in memory** (`src/rag/ingest.py:79`, `src/rag/api.py:155`, `src/rag/embed.py:115`). The worker extends one output list across all batches and retains it through page rendering and insertion. At 465 retained tokens per chunk, 2,000 chunks in one book take 1.77 GiB for ColBERT alone. Combined with about 2.1 GiB of fp32 weights, that leaves virtually no room on the 4 GB host for Torch, rendering or concurrent requests. This happens even with the default Sonnet configuration. Encode bounded batches into a temporary disk spool and stream them into the existing atomic publication transaction. Test peak RSS with a large single book.

2. **A missing head disables dense retrieval before fallback** (`src/rag/embed.py:82-89,133`, `src/rag/rerank.py:169,195`). An offline deployment with the old backbone cached but no linear head files fails during the first ranked list. Basic search and Sonnet also fail, and neither M3 fallback runs. Separate backbone initialization from optional head loading, permit dense-only inference on head failure, and surface the failure to the rerank handler when encode is requested. Test an old cache offline with each reranker.

3. **Backfill can silently replace a newer chunk’s vectors** (`src/rag/rerank_m3.py:51-61,33`, `src/rag/db.py:18`). After backfill reads a batch, a concurrent writer can delete the highest chunk and ingest a replacement. SQLite can reuse that integer primary key. INSERT OR REPLACE then overwrites the new vectors with the deleted text’s vectors. The FK succeeds and future backfills skip the corruption. Within the write transaction, conditionally insert only where ID and original text still match and the vector is absent. Count actual inserts. Test with two connections and a replacement during encode.

## Medium

4. **A basic-only evaluation can incur translation charges** (`src/rag/eval_retrieval.py:72-84,150`, `src/rag/cli.py:113`). With `--modes basic`, Korean questions still go to Claude, run a second search and produce translate metrics. An empty list also takes this path. Reject empty selections, skip client setup and translation for basic alone, and summarize only selected modes. Test with a client that fails on any call.

5. **R9 score parity depends on undocumented length settings** (`src/rag/embed.py:56,101-106`). [FlagEmbedding’s M3 inference code](https://github.com/FlagOpen/FlagEmbedding/blob/master/FlagEmbedding/inference/embedder/encoder_only/m3.py) defaults to 512 tokens for queries and passages. R10 uses 8,192. If R9 used defaults, a lexical match beyond token 512 can now change all three scores. The local R9 review does not record the actual invocation, so this is a conditional discrepancy. Recover the reference version and limits and compare component scores and shortlist IDs on mixed-length examples including over-limit passages. If the limits differ, remeasure at production lengths before relying on R9. Preserve dense index compatibility.

6. **The query cache can retain nearly 1 GiB** (`src/rag/embed.py:57,122-129`, `src/rag/api.py:245`). Sixty-four distinct 8,000-token searches retain about 1,000 MiB of fp16 token matrices even after requests finish. The lock serializes updates but does not limit retained bytes. Bound the LRU by bytes or bypass it for long inputs and use request-local reuse.

## Low

7. **Shortlist recall can understate cascade retention** (`src/rag/eval_retrieval.py:84,92-94`). With m3_keep 3 and final_k 6, an expected page ranked fifth reaches Sonnet but counts as lost. Use the effective maximum of both values for both retention comparisons and record that cutoff in the report.

8. **Cascade latency omits local scoring from the mode timing** (`src/rag/eval_retrieval.py:90-94,120-124`). The m3_sonnet mean measures only the Sonnet call. Comparing it directly to rerank understates the cascade by the entire M3 stage, especially during on-demand encoding. Report the per-question sum and label each component separately.

## Checks and limits

All 11 tests in tests/test_rerank_m3.py passed using fake embeddings. Static inspection agrees with FlagEmbedding’s encode path on sparse special-token filtering, repeated-token maximum, normalized CLS, and normalized ColBERT tokens after CLS through EOS without padding. The app shares the lock across embed and encode. The candidate and vector reads share a snapshot. The normal 30-hit load retains about 27 MiB at 465 tokens per hit. Both rerank fallbacks preserve their intended pools once dense retrieval succeeds.

Older basic and translate settings still compare equal. A legacy rerank answer lacks the new identifier and cannot match even the default Sonnet setting. This follows the explicit API comment. No live model parity run, paid evaluation or server memory benchmark was performed. Memory figures are estimates.

---

## Remediation (Claude)

| # | Fix |
|---|---|
| 1 | Ingest encodes in batches of 16 and spools ColBERT rows to a temporary file (`M3Spool`), reading one chunk back at a time inside the publish transaction; only sparse ids/weights stay in memory. |
| 2 | The heads are optional: if `colbert_linear.pt`/`sparse_linear.pt` cannot load, `embed()` runs dense-only and `encode()` raises `HeadsUnavailable`; ingest then indexes dense only and the m3 reranker reports a fallback (RRF order for `m3`, full pool to Sonnet for `m3_sonnet`). |
| 3 | Backfill inserts only if the chunk still holds the encoded text and has no vectors (`INSERT … WHERE EXISTS … AND NOT EXISTS`), and counts actual inserts; a replaced chunk is picked up again with its new text (test). |
| 4 | `--modes basic` makes no Claude calls (test); empty selections are rejected; only measured modes are summarized. |
| 5 | Parity checked end to end instead: the production code path (`rag eval-retrieval --modes m3`) reproduces R9's FlagEmbedding numbers exactly (golden R@1 77%, R@6 94%, MRR 0.84; cross-language 100%). Stored chunks average 417 tokens, max 618 (8 192 limit kept for dense compatibility). |
| 6 | Only texts of ≤512 tokens are cached (queries), so the 64-entry cache holds at most ~64 MiB. |
| 7 | Shortlist retention uses the effective cut `max(m3_keep, final_k)` for both RRF and m3, recorded as `m3_cut`. |
| 8 | `m3_sonnet_total_ms` reports local scoring + the Sonnet call. |

## Result on the golden sets (production code, server-equivalent index)

| Mode | Golden R@1 | R@3 | R@6 | MRR | Cross-lang R@1 | R@6 | Rerank time (Mac) | Cost / q |
|---|---|---|---|---|---|---|---|---|
| translate (RRF) | 54% | 83% | 91% | 0.70 | 90% | 100% | – | $0.001 |
| Sonnet 30 (R8, previous default) | 83% | 100% | 100% | 0.91 | 80% | 100% | 2.6 s | $0.039 |
| **m3** | 77% | 89% | 94% | 0.84 | **100%** | 100% | **28 ms** | $0 |
| **m3 → Sonnet 10 (new default)** | **94%** | 100% | 100% | **0.97** | 80% | 90% | 1.8 s | **$0.013** |

m3 kept the expected page in its top 10 for 35/35 and 10/10 questions (RRF top 10: 34/35).
