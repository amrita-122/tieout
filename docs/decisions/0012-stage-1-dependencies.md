# ADR 0012: Stage-1 dependencies

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
Stage 1 (eval harness + naive baseline) needs an LLM client, an embedder, a database layer, PDF text extraction and dev tooling.

## Decision
- **Runtime:** anthropic, openai (embeddings only), tiktoken (512-token chunking for the OpenAI embedder), sqlalchemy, psycopg[binary], alembic, pgvector, pydantic, pydantic-settings, httpx, pyyaml, pymupdf.
- **Dev:** pytest, ruff, mypy.
- **Database:** Docker image `pgvector/pgvector:pg17` (pgvector 0.8.x).
- **Versions:** latest stable, locked in uv.lock.
- **Baseline PDF parser:** PyMuPDF, as in the brief. It is AGPL-3.0, so it is used only for the naive baseline row.

## Consequences
Estimated cost per full naive eval run is about $1–3, mostly Sonnet judge calls; embedding the corpus once is about $0.20.

PyMuPDF must be removed or isolated before any deploy (stage 8) unless the project accepts AGPL. Revisit when stage 2 swaps in Docling.
