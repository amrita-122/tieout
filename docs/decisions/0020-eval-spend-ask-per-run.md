# ADR 0020: Stage-2 eval spend is approved per run

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #15

## Context
Stage 2 needs about 12 ablation rows with several dev tuning runs each; measured cost is about $0.25 per 75-question run plus re-indexing.

## Options
1. Stage budget (~$15, cap $25).
2. Cap $10.
3. Ask before every paid run.

## Decision
Option 3. Claude states the estimated $ and asks before every paid run (eval runs, re-embedding an index, query-transform LLM calls). Free work (parsing, tests, local CPU) needs no approval.

## Consequences
Running totals go in the session log.
