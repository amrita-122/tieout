# ADR 0004: Code computes numbers; LLM never does math

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the project brief (rev 52)

## Context
LLMs guess and mis-compute financial numbers. That is the core failure TieOut addresses.

## Decision
Numbers come from the facts table (XBRL/FIR) through get_fact, and arithmetic is done by the Python calculator. The claim verifier checks every numeric claim. Unverified numbers carry ⚠.

## Consequences
The verifier is a required stage on every generated answer and explanation.
