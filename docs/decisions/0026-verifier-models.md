# ADR 0026: Verifier models (claim split and entailment)

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** user (OPEN_QUESTIONS #5)

## Context
The in-pipeline claim verifier needs a model for claim splitting and narrative entailment. ADR 0007 names Haiku 5.5 for generation and Sonnet 5.5 as the eval judge, not this role.

## Options
1. Haiku 5.5 for both, all claims of an answer in one entailment call. Cheap; Sonnet stays the independent grader.
2. Sonnet 5.5 for entailment. Stronger on subtle table/numeric entailment; the system's checker and the grader would be the same model.

## Decision
Option 1 (`verifier.model`, `verifier.entail_model`). Numeric claims are checked in code, not by the model.

## Consequences
- If faithfulness on dev stays weak after the verifier, run one extra dev row with Sonnet entailment (asked per run, ADR 0020).
- Verifier cost/latency is measured as the difference between the facts-route and verifier rows.
