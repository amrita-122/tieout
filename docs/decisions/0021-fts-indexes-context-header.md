# ADR 0021: Full-text search indexes the context header

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #16

## Context
`chunks.tsv` was generated from `content` only. The brief says context headers are prepended to what is indexed; dense embeddings include them, but FTS could not match the company, period or section words in the header.

## Options
1. Keep FTS on content only.
2. Generate `tsv` from `coalesce(context_header, '') || ' ' || content`.

## Decision
Option 2, as its own migration before the hybrid row. The GIN index is rebuilt. Naive chunks have no header, so row 1 is unaffected.

## Consequences
The hybrid row measures FTS as the brief describes it. The BM25 row (ADR 0011) indexes the same text so the comparison stays fair.
