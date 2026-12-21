# ADR 0036: How the investigator agent is measured against a plain pipeline

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** the user (2026-12-15)

## Context
ADR 0005 requires each agent to be measured against a plain pipeline. The brief's ablation table has a "+ bounded agent loop" row with FinanceBench metrics, but the investigator explains changes, for which there is no gold answer.

## Options
1. Both: a FinanceBench row (agent graph vs run 65) plus explanation stats on the change set (plain single pass vs agent).
2. Change set only.
3. FinanceBench only.

## Decision
Option 1.
- **FinanceBench:** the investigator graph (plan → retrieve → draft → verify → decide, up to 2 retries that rewrite queries) answers FinanceBench through an adapter on the final stack; dev row first, then test, compared with run 65. Metrics as the ablation table.
- **Change set:** the same nodes run once (plain) vs the loop (agent), on dev then test: ✓-verified rate, unexplained rate, faithfulness, $/report, p95 latency.
- Each paid run is approved first (ADR 0020). Estimated ≈ $3–4 for both.

## Consequences
- The agent is kept only where it wins by enough to justify its cost; the trade-off goes in the README.
