# ADR 0046: Investment-advice guardrail: rules + Haiku classifier

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
BRIEF: an input/output guardrail refuses investment advice ("I can show what the filings say, not whether to buy").

## Options
1. Regex rules, then a Haiku 5.5 structured classifier on the input, plus a rule check on the output.
2. Rules only.

## Decision
Option 1. It is measured on a labelled set of about 60 prompts, split dev/test. Claude drafts the set and the user reviews it.

## Consequences
- Code in `src/tieout/guard/`; the set in `evals/guardrail/`.
- Each run costs ≈ $0.02 and is approved before it runs.
