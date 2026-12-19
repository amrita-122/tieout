# ADR 0054: Start stage 6 before stage 4's risk-factor scores

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user

## Context
Stage 4's numeric change detection is now scored (dev run 86, test run 87). The risk-factor scores still need the user's labels in `evals/changes/risk_sheet.csv` (0 of 152 done). Stage 6 (chat agent and MCP server) doesn't depend on them.

## Options
1. Score the numeric part now, start stage 6, and add the risk scores when the labels are done.
2. Finish the risk labels before starting stage 6.
3. Drop risk-factor scoring from stage 4's done-when.

## Decision
Option 1. Stage 6 starts on a branch cut from `stage-5-production`.

## Consequences
- Stage 4 stays open only for the risk-factor precision/recall, which are scored on dev and then on test once (`change_score --risk`, a small paid run).
- Stage-6 work must not change the risk matcher (`changes/risk.py`) or the change eval set. If it does, the risk scores are computed on the current matcher code.
