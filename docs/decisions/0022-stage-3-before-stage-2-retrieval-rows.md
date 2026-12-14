# ADR 0022: Start stage 3 before finishing the stage-2 retrieval rows

- **Status:** accepted
- **Date:** 2026-12-11
- **Decided by:** user

## Context
Stage 2 ingestion is done (check PASS on all 84 FinanceBench docs). On dev, row 2 (structure chunking at 384 tokens + context headers) is the best config: page R@5 0.493, correct 0.453. Parent–child (row 3) and the 256/512 size variants did not beat it. Remaining stage-2 rows are pre-filters, hybrid, BM25, query transforms, two-stage, rerank and context assembly (~$3 of dev runs). Numeric match is the weakest metric (0.27 on dev). TASKS.md runs stage 2 to completion before stage 3.

## Options
1. Start stage 3 now, on row-2 retrieval. Pros: targets the weakest metric first; facts/calculator do not depend on retrieval. Cons: the verifier row must be re-run on the final retrieval config.
2. Interleave: cheap stage-2 rows first, then stage 3.
3. Keep the order: finish stage 2 first.

## Decision
Option 1. Stage 3 starts on branch `stage-3-facts-verifier`, cut from `stage-2-ingestion-retrieval`.

## Consequences
- Stage 2 stays "in progress"; its retrieval rows resume after stage 3 (or interleaved when the user says so). Its done-when is unchanged.
- The router's narrative route and the verifier use row-2 retrieval (`configs/struct.yaml`) until stage 2 finishes.
- Stage-3 dev rows are labelled "on row-2 retrieval". The verifier row in the test table is (re-)run on the final retrieval config once stage 2 is done (~$0.30–0.60 extra), so the cumulative ablation table keeps its order.
- Eval spend is still asked per run (ADR 0020).
