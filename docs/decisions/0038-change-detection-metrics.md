# ADR 0038: Change-detection metric definitions

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** user (OPEN_QUESTIONS #31)

## Context
The stage-4 plan said the materiality threshold would be "tuned on dev". But gold "material move" labels are derived by code from the user's checked filing values, using the same rule the detector applies to XBRL values. Tuning that rule moves gold and prediction together, so it cannot be tuned against these labels.

## Options
1. Approve the definitions as drafted. The rule (±10%, floors $10M / $0.05 per share / 1M shares) is a fixed product setting. The metric measures whether XBRL-based detection reproduces what the filing text shows.
2. Independent gold materiality. The user also labels "material: yes/no" by judgement, and the rule is tuned on dev. This means more labelling, and the labels are subjective.

## Decision
Option 1. The definitions in `evals/METRICS.md` › "Stage 4 additions" are approved as drafted. Risk-matching parameters (w, match threshold, unchanged-text cut) are still tuned on the dev risk labels only.

## Consequences
- The materiality rule is not tuned, and ABLATION.md states this.
- Per-type P/R/F1 and the false-flag rate (Wilson CIs) are reported on dev and then once on test.
- The plan's "tuned on dev" for materiality is superseded by this ADR.
