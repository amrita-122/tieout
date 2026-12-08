# ADR 0002: Postgres full-text search instead of exact BM25

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the project brief (rev 52)

## Context
Lexical search is needed for hybrid retrieval. True BM25 needs an extension or an outside index.

## Decision
Postgres FTS: a tsvector with a GIN index, ranked by ts_rank_cd. It updates incrementally and is RDS-compatible.

## Consequences
ts_rank_cd has no IDF. ADR 0011 adds a measured BM25 comparison.
