# Task M1: RAG PoC project skeleton + PDF ingestion pipeline

Project root: the project root (not a git repo yet; work only inside this folder).
Design doc: `docs/SPEC.md` — read sections 1.1, 3, 4, 5, 6 before starting. This task is milestone **M1** only.

## Build

1. **Project setup** — `uv` project, Python 3.12, `pyproject.toml` with a `rag` console script, package at `src/rag/`. `.gitignore` (data/, .env, .venv, __pycache__). `.env.example` with `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY`. `config.yaml` with chunk size, overlap, render dpi, embed model names, db path.
   - Use a uv-managed Python (system/Homebrew Python may lack `enable_load_extension`, which sqlite-vec needs). FTS5 `trigram` needs SQLite >= 3.34: check at startup and fail clearly.
2. **`db.py`** — create the schema exactly as SPEC §5: `documents`, `chunks`, `chunks_fts` (FTS5, `tokenize='trigram'`, external content + sync triggers for insert/update/delete), `chunks_vec` (sqlite-vec `vec0`, `FLOAT[1024]`), `page_images`, `meta`. Store `embed_model`, `embed_dim`, `schema_version` in `meta`; on open, warn if the configured embed model/dim differs from `meta`.
3. **`loaders/pdf.py`** (pymupdf) — per-page text with `sort=True`; detect section headings (`^\d+\.\d+` such as "1.6 sp3 Hybrid…" or "1.6: …", plus chapter summary) and track the current section across pages; flag pages that contain image objects (`has_figures`); render each page to PNG at 150 dpi → `data/pages/<doc_id>/<page>.png`. Skip pages with no text layer with a warning (no OCR).
4. **`cleanup.py`** — text cleanup per SPEC §6:
   - join line breaks *inside* Korean words (Hangul syllable + `\n` + Hangul syllable, e.g. `쌓음 원\n리(Aufbau principle)` → `쌓음 원리(Aufbau principle)`, `파울\n리의` → `파울리의`). Be conservative: keep real paragraph breaks. Some Korean pages also come out with sentence fragments out of order (e.g. page 2, page 4 `두\n직으\n로`); try reordering by block coordinates, but don't over-engineer — page images (M3) will cover what can't be fixed. Report how many pages still look scrambled;
   - attach lines that are only punctuation (`.`) to the previous line;
   - remove repeated headers/footers (lines that recur on ≥50% of pages, e.g. `1장. 구조와 결합 (Structure and Bonding) 2`, LibreTexts page footers/URLs);
   - collapse whitespace; leave English text intact.
   Write raw and cleaned text per page to `data/debug/<doc_id>/page-<n>.raw.txt` / `.clean.txt`.
5. **`chunking.py`** — ~500 tokens, 15% overlap, section boundaries first, paragraph split inside long sections. Prefix each chunk with `[<section title>]`. `locator` JSON = `{"page": n, "section": "1.6"}` (page of chunk start; add `"pages": [a,b]` if it spans). Token count: a simple local estimator is fine (no API calls).
6. **`embed.py`** — `Embedder` interface. `VoyageEmbedder` (voyageai SDK, `voyage-3.5`, `input_type="document"`, batches of 128, retry with backoff) and `FakeEmbedder` (deterministic hash-based 1024-dim unit vectors; sets `meta.embed_model="fake"`). Missing `VOYAGE_API_KEY` without `--no-embed` → clear error.
7. **`ingest.py`** — sha256 of the file → skip if already indexed; otherwise load → cleanup → chunk → embed → write `documents`/`chunks`/`chunks_vec`/`page_images` in **one transaction per document** (roll back that document on any error; PNGs of a failed document are removed).
8. **`cli.py`** — `rag ingest <paths...> [--no-embed]`, `rag stats` (per document: pages, chunks, figure pages, sections found; totals), `rag reset` (delete data/ after a `--yes` flag).

**Out of scope:** retrieval, Claude calls, UI, eval (later milestones). Do not call the Voyage or Anthropic APIs at all in this task — use `--no-embed` everywhere.

## Tests (pytest)
- cleanup: the Korean examples above, punctuation-only lines, header/footer removal, English untouched.
- chunking: sizes within bounds, overlap present, no chunk crosses a section boundary unless the section itself is tiny, locator correct.
- db: schema creates; FTS triggers keep `chunks_fts` in sync; a trigram query for a Korean 3-char term (e.g. `오비탈`) finds the chunk.
- ingest: run on the LibreTexts PDF with FakeEmbedder; second run skips by hash; a forced error mid-document leaves no rows and no PNGs.

## Inputs (read only — do not modify, move, or copy elsewhere)
- `samples/libretexts-ch1/LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf` (87 pages, English)
- `~/Downloads/유기화학_1장_구조와결합.pdf` (23 pages, Korean; note: the filename may be NFD-normalized on disk — open it by the path as listed by the filesystem)

## Constraints
- Edit only inside the project root, and do not edit `docs/` or `samples/`.
- Do not `git init` or commit.
- Network only for installing packages with uv.

## Done = report back with evidence
1. `uv run pytest -q` output.
2. `uv run rag ingest samples/libretexts-ch1/*.pdf "~/Downloads/유기화학_1장_구조와결합.pdf" --no-embed` output, then the same command again showing both skipped.
3. `uv run rag stats` output (expect 87 + 23 page images; list of sections found per document — should include 1.1–1.12 for both).
4. Before/after cleanup excerpt for page 4 of the Korean PDF (the `쌓음 원리` / `파울리` area).
5. Anything that did not work or that you decided differently from the spec, and why.
