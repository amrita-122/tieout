# ADR 0030: Method for the remaining stage-2 ablation rows

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #30

## Decision
1. **Query transforms:** each of the five (rewrite, multi-query, HyDE, decomposition, routing) gets its own dev row. Only the best one on dev gets a test row.
2. **Cumulative stack:** a technique stays in the stack only if it improves dev page R@5 without lowering dev correctness beyond noise (CI overlap). Otherwise it still gets its own row, and later rows are built without it.
3. **RRF k tuning:** a `--retrieval-only` eval flag skips generation and the judge, so k ∈ {20, 60, 100} is tuned on dev retrieval metrics at about $0 (query embeddings only). These runs are logged like any other.
4. **Rerankers:** both `bge-reranker-base` and `bge-reranker-v2-m3` (ADR 0019) get dev and test rows.

## Consequences
The test table gets one row per technique (one for query transforms). Rows that are dropped from the stack are marked so in `evals/ABLATION.md`.
