# ADR 0028: Stage-2 completion runs approved as one batch, $10 cap

- **Status:** accepted (amends ADR 0020 for stage-2 completion only)
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #28

## Context
ADR 0020 asks before every paid run. Finishing stage 2 needs about 12 dev rows, 9 test rows, smoke runs and the ADR 0022 verifier re-run, estimated at ≈ $7.80 from past run costs (a plain row is about $0.27, mostly the Sonnet judge).

## Options
1. Approve the batch with a hard cap.
2. Keep asking per run.

## Decision
Option 1. Every paid run needed to finish stage 2, plus the ADR 0022 verifier test re-run, is approved up to **$10 total**. Claude tracks cumulative spend from the logged run costs and stops to report before a run that could push the total past $10. Every run is still logged with its config, SHA, metrics and cost. All other paid work still follows ADR 0020.

## Consequences
Stage-2 rows run without a per-run prompt. The session log records the running total.
