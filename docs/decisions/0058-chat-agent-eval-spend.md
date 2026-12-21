# ADR 0058: Chat-agent eval spend

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #44, option A)

## Context
The chat agent must be measured on FinanceBench against the plain pipeline (run 65). Each full run is estimated at $1.20 with the Sonnet judge (ADR 0020: ask before paid runs).

## Options
1. Up to $4: one dev run, one dev re-run after fixes, one locked-test run.
2. Up to $2, dev only.

## Decision
Option 1. Small smoke runs (`--limit`) count toward the $4.

## Consequences
- Stop and ask before going over $4, or before any extra full run.
- Tuning uses dev only, and test runs once (ADR 0013).
- Per BRIEF, the agent serves chat only if it beats the plain pipeline by enough to justify its cost.
