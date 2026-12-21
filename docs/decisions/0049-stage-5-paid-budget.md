# ADR 0049: Stage-5 paid runs: $5 budget

- **Status:** accepted
- **Date:** 2026-12-17
- **Decided by:** user

## Context
ADR 0020 asks before each paid run. Stage 5 has several small paid runs: cache replay, red-team, guardrail eval, the live poll and an optional index gate trial. Together they are about $1.7 required plus about $0.7 optional. After the stage-4 batch the balance was about $1.8; the user added credits.

## Options
1. Ask before every run (ADR 0020 as is).
2. A $5 total budget for the stage-5 runs, which the user approved.

## Decision
Option 2: up to **$5** for stage-5 runs in total, metered (CostMeter) and logged in `evals/runs.jsonl`. Within it:
- The cache replay (≈ $0.15) runs at once.
- The red-team run waits for the user's review of the set (ADR 0045; answered 2026-12-17: review first).
- The guardrail eval waits for the user's review of its prompts (ADR 0046).
- The first live SEC poll still needs its own approval (ADR 0041), as it is outward-facing.
A run that would take the total past $5 stops and asks.

## Consequences
- Spend so far: cache replay $0.154 (run 75).
- OPEN_QUESTIONS #33's re-run (≈ $0.55) is a metric decision, not only spend, so it still waits on the user.
