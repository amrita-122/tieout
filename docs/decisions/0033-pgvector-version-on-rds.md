# ADR 0033: pgvector ≥ 0.8 everywhere; confirm RDS support before deploy

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #7

## Context
Filtered top-k retrieval depends on pgvector's iterative index scans (`hnsw.iterative_scan`), added in pgvector 0.8. Stage 2 also showed they are needed even *without* metadata filters: all index versions share one HNSW index, and without iterative scan a top-50 query returned only about 42 rows at 0.84 recall (commit 1b6d08a). Stage 8 deploys to AWS RDS, whose supported pgvector version must be checked.

## Decision
- Locally: keep pgvector pinned at ≥ 0.8 (currently 0.8.7 in `docker-compose.yml`).
- Before stage 8: confirm that the chosen RDS Postgres version ships pgvector ≥ 0.8.
- Fallback if it doesn't: raise `hnsw.ef_search` and over-fetch k, and measure the recall loss as part of the deploy check.

## Consequences
The stage-8 RDS task keeps its "confirm the iterative-scan version" check, now pointing to this ADR.
