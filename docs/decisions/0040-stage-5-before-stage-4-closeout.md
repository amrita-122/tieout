# ADR 0040: Start stage 5 before stage 4's change-detection scores

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
Stage 4 is built and measured, apart from change-detection P/R/F1. Those scores need the user's hand labels (`evals/changes/numeric_sheet.csv`, `risk_sheet.csv`), which are not done yet. Stage 5, the production layer, does not depend on them.

## Options
1. Start stage 5 on a branch cut from `stage-4-change-report`, and close stage 4 when the labels arrive.
2. Merge stage 4 into main first, then branch.

## Decision
Option 1. Branch `stage-5-production` is cut from `stage-4-change-report`.

## Consequences
- Stage 4 stays "in progress" until dev and then test change-detection scores, ABLATION.md and the README section are done.
- Stage-5 work must not change the change detector or the change eval set. If it does, the stage-4 scores are computed on the stage-4 branch's code.
