# ADR 0032: Risk-factor change detection is 10-K → 10-K only

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #2

## Context
Most 10-Qs only say "no material changes to the risk factors in our 10-K", so a 10-Q → 10-Q or 10-K → 10-Q risk-factor diff would find almost nothing, and an eval built on it would mostly measure empty sections.

## Options
1. Risk-factor diffs and their eval cover 10-K → 10-K only.
2. 10-K → 10-K, plus any explicit risk-factor updates that 10-Qs contain.

## Decision
Option 1. Risk-factor splitting, matching and the hand-labelled risk-factor changes in the planted-change eval set cover **consecutive 10-Ks only** (Item 1A vs Item 1A).

## Consequences
- 10-Qs still get numeric diffs and restatement detection. Only the risk-factor section is out of scope for them.
- TASKS.md stage 4: "10-K focus" becomes "10-K → 10-K only (ADR 0032)".
- A 10-Q that does update its risk factors is not reported as a risk-factor change. The README lists this under known limitations when stage 4 ships.
