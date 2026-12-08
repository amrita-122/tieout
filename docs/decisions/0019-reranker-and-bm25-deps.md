# ADR 0019: Reranker (sentence-transformers) and bm25s dependencies

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #14

## Context
Stage 2 needs a cross-encoder reranker (brief: bge-reranker on CPU) and `bm25s` for the BM25-vs-FTS ablation row (ADR 0011).

## Decision
Add `sentence-transformers` (CrossEncoder) and `bm25s`, with these conditions:
1. The reranker model is a config value (`RERANKER_MODEL`). Both `BAAI/bge-reranker-base` and `BAAI/bge-reranker-v2-m3` are supported. No silent fallback: each runs as its own ablation row (quality + CPU latency), and the trade-off goes in the README.
2. PyTorch is CPU-only, installed from https://download.pytorch.org/whl/cpu, so no CUDA builds are pulled.
3. Model weights stay out of the Docker image: they download to a mounted cache volume via `HF_HOME`.
4. Cost is bounded: rerank the top 30 candidates, `max_length=512`, batched.
5. Reranker scores are cached for eval runs, keyed by (query, chunk content_hash, model).
6. All new dependency versions are pinned in the lockfile.
7. `bm25s` is eval-only per ADR 0011: an ablation row comparing true BM25 vs Postgres FTS, not in the production retrieval path. Its index is rebuilt per index_version only during eval runs.
8. Build order is unchanged: ingestion and non-rerank rows first. This approval only means no re-asking when the rerank rows are reached.

## Consequences
Two rerank ablation rows instead of one. README gets a reranker quality/latency trade-off note.
