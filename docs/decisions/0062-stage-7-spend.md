# ADR 0062: Stage-7 spend

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (stage-7 planning)

## Context
Stage 7 needs embeddings for the municipal corpus, dev and test eval runs for three configs, and municipal change reports. The estimate was ≈ $3.50 with faithfulness on test (≈ $1.50 without), based on runs 54, 65 and 89–91.

## Options
1. $5 hard cap, faithfulness judged on the test runs of the final stack and the agent.
2. $2.50 cap, no faithfulness.

## Decision
Option 1, as one batch (like ADRs 0039 / 0049). Smoke runs count toward the cap.

## Consequences
- Stop and ask before going over $5, or before any extra full test run.
- The municipal table has a faithfulness column comparable to the FinanceBench table.
