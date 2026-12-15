# R10 review: bge-m3 rerank (report only)

Review the uncommitted changes (`git diff` + new files) for bugs. Do NOT edit source
files. Write `docs/verification/R10-review.md` (findings ranked by severity, each with
file:line, scenario, and a suggested fix), then finish.

## What changed
- `src/rag/embed.py`: BgeM3Embedder now loads bge-m3 via transformers plus its
  `colbert_linear.pt` / `sparse_linear.pt` heads and returns dense + sparse + ColBERT from
  one forward (`encode`). Dense must equal the old sentence-transformers output (checked:
  cos 1.0 against stored vectors). Single-text calls are LRU-cached so the English query
  encoded for dense search is reused by the reranker.
- `src/rag/db.py`: new `chunk_m3` table (float16 ColBERT blob, int32 sparse ids, float32
  weights), FK to chunks with ON DELETE CASCADE.
- `src/rag/rerank_m3.py`: pack/unpack, FlagEmbedding-style scores (dense dot, sparse
  lexical match, ColBERT MaxSim / query tokens; combined 0.4/0.2/0.4), `rerank`,
  `backfill`; missing vectors are computed on the fly (not stored).
- `src/rag/ingest.py`: stores chunk_m3 rows when the embedder can encode.
- `src/rag/rerank.py`: `bilingual_retrieve` in "rerank" mode uses `config.reranker`
  (`sonnet` | `m3` | `m3_sonnet`); m3 runs inside the read transaction on the English
  query; on failure: `m3` keeps the RRF order, `m3_sonnet` sends the full pool to Sonnet.
- `src/rag/config.py`: `reranker`, `m3_keep` with validation. `src/rag/api.py`:
  `SharedEmbedder.encode`, `AnswerSettings.reranker` (only in rerank mode, omitted when
  None so older answers still match). CLI `rag m3-backfill`; `eval-retrieval --modes`.
- Web: types and the log detail show the reranker.

## Look especially at
- Fidelity to FlagEmbedding's BGEM3 inference (special tokens excluded from sparse, which
  tokens ColBERT keeps, normalization, truncation) — the accuracy decision rests on R9's
  FlagEmbedding measurement.
- Thread safety: the app embeds from request threads and the indexing worker
  (`SharedEmbedder` lock); the query cache; the read transaction around m3 rerank.
- Memory and speed on a 4 GB, 2-vCPU server: blobs of ~1 MB per chunk, 30 per question;
  DB grows to ~3 GB; anything that loads too much.
- Duplicate-answer settings compatibility, config defaults, fallbacks and reports.
