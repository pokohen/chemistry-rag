# R8: bge-reranker-v2-m3 vs Claude Sonnet rerank (2026-12-15)

Retrieval only (no answers), on the server-equivalent index (23 documents, 3,331 chunks).
Every reranker reorders the same 30-candidate bilingual RRF pool; recall counts the
expected page within the top 1/3/6. Golden = 35 answerable questions (Morsch pages),
cross-language = 10.

| Mode | Golden R@1 | R@3 | R@6 | MRR | Cross-lang R@1 | R@6 | Cost / question |
|---|---|---|---|---|---|---|---|
| basic (Korean query, RRF) | 0% | 14% | 40% | 0.12 | 60% | 90% | $0 |
| translate (Korean+English, RRF) | 51% | 83% | 91% | 0.69 | 90% | 100% | $0.001 |
| **Sonnet rerank (current)** | 83% | 100% | 100% | 0.91 | 80% | 100% | $0.039 |
| bge, Korean question | 40% | 71% | 91% | 0.59 | 80% | 90% | $0 |
| bge, English question | 74% | 86% | 94% | 0.82 | 100% | 100% | $0 |
| bge (Korean) top 10 → Sonnet | 86% | 100% | 100% | 0.93 | 70% | 90% | $0.013 |
| **bge (English) top 10 → Sonnet** | **94%** | 100% | 100% | **0.97** | 80% | 90% | **$0.013** |

(Costs exclude the shared $0.001 translation. The bge(English) cascade row comes from a
second pass over the same index with the same code path, `cascade_en` in `eval_retrieval.py`.)

## Time
- Mac (Apple GPU, MPS): bge scores 30 candidates in about 2.4 s; Sonnet rerank about 2.6 s
  (30 candidates) or 1.6 s (10 candidates).
- **Server (t4g.medium, 2 vCPU, no GPU): bge needs about 134 s for 30 candidates and
  47 s for 10** (after a 59 s model load). Not usable for answering there.

## Findings
- bge scores the Korean question against mostly English passages poorly; with the
  English translation it is close to Sonnet (74% vs 83% R@1) at no API cost.
- bge as a first cut never dropped the answer page on the golden set (top 10 kept it
  100%), so bge(English) → Sonnet was the most accurate and cost a third of the
  Sonnet-only rerank. On the 10 cross-language questions it lost one question at R@6
  (n=10: one question = 10 points, Sonnet's ordering is not deterministic).
- Decision: production keeps Sonnet rerank (the server CPU cannot run bge in time).
  The cascade is the better choice on hardware with a GPU (or a larger CPU instance),
  where it would cut rerank cost by about two thirds.
