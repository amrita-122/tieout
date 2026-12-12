# Rewritten commit SHAs

On 2026-12-11 the Claude co-author trailer was removed from every commit (`git filter-branch --msg-filter`). File trees are unchanged; only SHAs changed. Eval runs in `runs.jsonl` and `ABLATION.md` keep the SHA they ran at; look it up here.

| Old | New | Subject |
| --- | --- | --- |
| 22fc9b6 | 584ee04 | Scaffold project docs: CLAUDE.md, brief, tasks, open questions, ADRs 0001-0011 |
| 63c6e97 | a9f5db1 | Record MVP line and SEC User-Agent decisions; add .env.example |
| dbdd657 | 7d4dbb3 | Stage 1: repo setup, FinanceBench download, usability check, locked 50/50 split |
| 1a3284a | efe8ded | Stage 1: schema, LLM provider, metrics, judge, naive pipeline, eval runner |
| 5500bdd | d2387f1 | Read ANTHROPIC_API_KEY from .env in AnthropicProvider |
| b4ddf4c | bed2e3a | Strip NUL bytes from PyMuPDF page text before storing |
| 6222a30 | 4a59102 | Stage 1 done: naive baseline row 1 (dev + one test run) |
| 4be8663 | 8571499 | Log eval runs 1-3 (smoke, naive dev, naive test) |
| 7f888b9 | c2086f5 | Stage 2 decisions: Docling OCR off, schema additions, parse cache (ADRs 0014-0016) |
| b844b7c | 356bfff | Stage 2: schema migration (concept_aliases, chunks.bbox/parent_id, pages.render_path) |
| fad77c2 | 4e4b3b8 | Stage 2 decisions: quarantine JSONL, chunks.meta, reranker/bm25 deps, per-run spend (ADRs 0017-0020) |
| cb66275 | 2457222 | Stage 2: fetch step (raw_hash, skip-on-same-hash, allowlist, rate limit); add Docling (CPU torch) |
| 4417c5f | 9ebdcf2 | Stage 2: chunks.meta jsonb migration (ADR 0018) |
| 14d08cd | 7b43488 | Stage 2: Docling parse cache, clean, dedupe, section paths, tables, metadata, injection scan |
| 4c67c98 | 416a1c2 | Stage 2: structure-aware index + parent-child, pre-filters, FTS, RRF, rag pipeline, row 2-3 configs |
| e18801f | cd1cc73 | Stage 2: query transforms, two-stage doc-page-chunk, context assembly, BM25 eval row (bm25s) |
| 19247bb | 875737f | FTS indexes context header + content (ADR 0021) |
| f161027 | b5b500d | Fix FTS test for header indexing (ADR 0021) |
| 27859fb | 575ff01 | Session log: stage 2 progress |
| da5dfce | 8597300 | Ingest v2: Item text lines as headings, scale notes not; section-level scale inheritance (scale_source) |
| 3de704b | c558d4a | Ingestion check passes on all 84 docs; chunk-size variant configs (256, 512) |
| 6ab7475 | 9d9f627 | Tick bbox and full-metadata tasks (verified on struct-v1 chunks) |
| 98f872f | 94d8149 | Row 2 dev: structure chunking + context headers (run 5) |
| 5f268b2 | d81f80b | Row 3 dev: parent-child (run 7); no gain over row 2 |
| 2183794 | a79526b | Row 2 size variants on dev (runs 8, 9): 384 stays default; session log |
| 3dd43b7 | dd2b729 | ADR 0022: start stage 3 before the remaining stage-2 retrieval rows |
| 9c4792d | f6491a6 | ADR 0023 (facts columns), ADR 0024 (first SEC requests) |
| 2a64f5c | 4743c16 | Facts table migration and XBRL companyfacts loader (ADR 0023, 0024) |
