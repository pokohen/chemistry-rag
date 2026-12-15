# R9: How to make bge-reranker-v2-m3 fast enough on our server (report only)

You are reviewing options, not changing code. Do NOT edit source files, do NOT run
anything on the production server (you have no access; don't try). Write your report to
`docs/verification/R9-bge-latency-review.md`, then finish.

## Goal
Rerank the bilingual RRF candidate pool with bge-reranker-v2-m3 (or a close substitute)
within ~3 s per question on the production server, keeping accuracy close to
"bge(English question) top 10 -> Sonnet" or at least "bge(English)" alone.

## Facts (measured 2026-12-15, see docs/verification/R8-bge-vs-sonnet.md)
- Server: EC2 t4g.medium (Graviton2, 2 vCPU, 4 GB RAM, ~2.8 GB free while the app
  runs, 11 GB disk free, no GPU), Ubuntu, Python 3.12, torch CPU, sentence-transformers
  CrossEncoder, fp32, max_length 512, batch_size 8. The app already keeps bge-m3
  (the embedder, same XLM-R large backbone) in memory.
- Server timing: model load 59 s; 10 pairs 47 s; 30 pairs 134 s (repeatable).
- Mac (Apple GPU, MPS): 30 pairs ~2.4 s.
- Chunks are ~465 tokens (max 500); the reranker sees question + chunk.
- Accuracy (35 golden / 10 cross-language questions, recall of the expected page):
  Sonnet rerank R@1 83%/80%; bge(Korean q) 40%/80%; bge(English q) 74%/100%;
  bge(English) top10 -> Sonnet 94%/80% at $0.013 vs $0.039.
  bge's top 10 of 30 kept the answer page 100% of the time.
- Code: `src/rag/rerank_bge.py`, `src/rag/eval_retrieval.py`, `src/rag/rerank.py`,
  `src/rag/retrieve.py`, `config.yaml`.

## What to cover
1. Is 134 s plausible for this model on this CPU, or does something look wrong
   (threads, burst credits, fp32 path, padding to 512, batch size)? What would you
   check first?
2. Ranked options with expected speedup, accuracy risk, effort, and cost, e.g.:
   shorter max_length / passage excerpts, fewer candidates, ONNX Runtime / int8
   quantization (ARM64), torch threads/bf16, smaller or distilled rerankers that
   handle Korean+English, reusing bge-m3 (already loaded) for ColBERT/sparse scoring,
   caching, skipping rerank when RRF is confident, a different instance type
   (c7g/c8g, GPU), running the reranker elsewhere. Add anything better you know.
3. A concrete recommendation (one primary path, one fallback) and the benchmark you
   would run to confirm it (what to measure on the server, what on the golden set).
Keep it concise: a table plus short reasoning. State uncertain numbers as estimates.
