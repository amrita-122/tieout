# ADR 0025: Faithfulness metric and two added reported fields

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** user (OPEN_QUESTIONS #20, option A)

## Context
The stage-3 done-when needs faithfulness before and after the verifier; METRICS.md did not define it. The harness also needed to show numeric match before the verifier and the full per-query pipeline cost.

## Options
1. Eval judge (Sonnet 5.5) splits each answer into claims and labels each supported/unsupported against the context the pipeline showed.
2. Ragas faithfulness (new dependency).
3. The verifier's own counts (the system grades itself).

## Decision
Option 1 (`evals/faithfulness.py`, enabled by `judge.faithfulness: true`). Per answer: supported / total claims; answers with no claims are excluded and counted (`faithfulness_n`). Scored on the draft (`faithfulness_draft`) and the final answer of the same run. Also accepted: `numeric_match_before_verifier` (the existing metric on the draft) and `usd_per_query_all` (all pipeline-side calls; judge and index build excluded). Existing definitions are unchanged.

## Consequences
- Measured cost: ≈ $0.72 per 75-answer pass (the estimate in OPEN_QUESTIONS #20 was $0.15); a before/after pass on one run ≈ $1.43.
- METRICS.md documents the three fields. Faithfulness judge cost is counted in `usd_judge_total`.
- The faithfulness judge is not calibrated by the 30 correctness labels; spot-check its claim labels on dev before relying on small differences.
