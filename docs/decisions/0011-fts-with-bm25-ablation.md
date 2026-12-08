# ADR 0011: Postgres FTS ships; BM25 measured as an ablation

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
ts_rank_cd has no IDF and only crude length normalization, so in theory its lexical ranking is worse than BM25. BM25 inside Postgres needs extensions that managed RDS likely doesn't support. An outside BM25 index would sit outside the SQL ACL pre-filter.

## Decision
Postgres FTS is the production lexical path (ADR 0002 stands). In stage 2, add an offline BM25 run (`bm25s`) on dev, fused with dense results the same way, as its own ablation row.

## Consequences
If BM25 wins clearly, switching needs a new ADR with the user's approval, including how ACL pre-filtering would be preserved.
