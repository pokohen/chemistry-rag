# Task M2+M3: local bge-m3 embeddings, hybrid retrieval, Claude answers with citations and page images

Project root: the project root (you built M1 here). Read `docs/SPEC.md` v0.3 sections 3, 7, 8 first. **Design change since M1: the only external API is Claude.** Voyage is dropped entirely (embeddings and rerank).

## 1. Embeddings: local bge-m3 (replaces Voyage)
- `BgeM3Embedder` via `sentence-transformers`, model `BAAI/bge-m3`, 1024-dim, `normalize_embeddings=True`, batch encode, device auto (`mps` on Apple Silicon if available, else cpu). No query/document prefixes are needed for bge-m3.
- Remove `VoyageEmbedder`, the voyageai dependency and `VOYAGE_API_KEY` from code, `config.yaml` and `.env.example`. Keep `FakeEmbedder` for tests. `config.yaml`: `embed_model: BAAI/bge-m3`, `embed_dim: 1024`.
- Model download (~2 GB to the Hugging Face cache) is allowed network use. Tests must not download it: use FakeEmbedder in tests.
- Rebuild the index with real embeddings: `uv run rag reset --yes`, then ingest both PDFs **without** `--no-embed`. Report embedding time.

## 2. Small M1 fix
- Cleanup over-joins Korean words across a line break when the previous line ends with a complete word, e.g. `전자만을\n채울` → `전자만을채울` (should be `전자만을 채울`). Insert a space instead of joining when the line ends with a common particle/ending (을 를 이 가 은 는 의 에 로 고 서 며 과 와 도 만 및 등, or a closing parenthesis/punctuation). Add a test.

## 3. Retrieval (`retrieve.py`) — SPEC §7
- BM25 via FTS5 `bm25()` top `bm25_k` (20) + sqlite-vec KNN top `vec_k` (20) → RRF `Σ 1/(60 + rank)` → top `final_k` (6).
- FTS query building: escape FTS5 syntax; the trigram tokenizer needs terms of ≥3 characters, so drop shorter terms from the FTS query (vector search covers them).
- Optional `query_translate: on|off` (default off): before retrieval, one `claude-haiku-5-5` call returns English keywords for the (Korean) question; append them to the BM25 query only. Keep it short (`max_tokens` ~200, `output_config={"effort": "low"}`).
- Return each hit with chunk id, text, locator, document file name, scores (bm25 rank, vec rank, rrf).

## 4. Answer generation (`generate.py`) — SPEC §8
Use the official `anthropic` Python SDK (no raw HTTP). Model `claude-opus-5-5`.
- Streaming: `client.beta.messages.stream(...)`, print `stream.text_stream` deltas live, then `stream.get_final_message()`.
- Request: `max_tokens=16000`, `thinking={"type": "adaptive"}`, `output_config={"effort": "medium"}` (set explicitly), `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. If the installed SDK version rejects `fallbacks` on this call, upgrade the SDK; if it still fails, drop fallbacks and report it — do not hand-roll HTTP.
- System prompt: one fixed string with `cache_control={"type": "ephemeral"}` on its text block. Content: answer only from the provided documents; if they don't contain the answer, say so plainly; when using a figure, cite its page number; answer in Korean.
- User content: one `document` block per retrieved chunk — `{"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": <chunk text>}, "title": "<file> p<page> §<section>", "citations": {"enabled": True}}` — then (M3) page images, then the question text block.
- **Page images (M3):** when `images: on` (default on), add up to `image_pages` (3) PNGs of the pages of the top chunks, preferring `has_figures=1`, as `{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}`. Downscale so the long side is ≤ 1568 px before sending.
- Check `stop_reason` before reading content: on `"refusal"` print a short notice. Collect citations from text blocks (`cited_text`, `document_index`, `document_title`) and print them as numbered footnotes after the answer.
- Print a usage line: input/output tokens, `cache_read_input_tokens`, images sent, elapsed time, time to first token.
- Auth: load `.env` with python-dotenv, then the zero-arg `anthropic.Anthropic()` (it also picks up `ant auth login`). **Never print, log or read out the key value.** If no credential is available, fail with a clear message.

## 5. CLI
- `rag ask "<question>" [--images on|off] [--translate on|off] [--k 6] [--show-chunks]`
- `rag search "<question>"` — retrieval only, prints ranked hits with scores (no Claude call).

## Tests (no network, no API)
Retrieval ranking with FakeEmbedder; FTS query escaping incl. short Korean terms; RRF math; prompt assembly (document blocks, image block count/size, titles); citation footnote formatting from a canned response object; cleanup particle rule.

## API budget
Real Claude calls only for the evidence below: at most **8** `rag ask` runs in total. `rag search` is free — use it for retrieval checks.

## Constraints
- Edit only inside the project root; do not edit `docs/`, `samples/`, `eval/`, or `.env`.
- Do not `git init` or commit.

## Done = report back with evidence (write `data/verification/M2-report.md`)
1. `uv run pytest -q`.
2. Re-index output with bge-m3 (chunks per doc, embedding time) and `rag stats`.
3. `rag search` for 3 golden questions (`eval/golden.jsonl` ids t16, t20, i04): top 6 hits each — is the expected page among them?
4. `rag ask` for t16 and t21 with `--images off`; i01 and i04 with `--images off` and again with `--images on`; u01 (should say the document doesn't cover it). Show answer, footnotes, usage line for each.
5. Anything that didn't work or that you decided differently, and why.
