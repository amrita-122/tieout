# ADR 0039: Stage-4 paid runs as one capped batch

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** user (OPEN_QUESTIONS #32)

## Context
Stage 4's paid runs were estimated at ≈ $5.9, above the plan's $3–4. ADR 0020 asks before each paid run. The user chose one capped batch (like ADR 0028) and said the Anthropic account holds $6.60.

## Options
1. One batch with a hard cap, run in a fixed order, dev before test.
2. Ask before each run (ADR 0020).
3. The batch without explanation faithfulness (≈ $4.2).

## Decision
Option 1. The user approved a $7 cap. Because the account balance is $6.60, the cap is enforced at **$6.00** of metered spend: the meter is an estimate, and running the account to zero would make runs fail mid-way.

Order:
1. FinanceBench agent: a smoke test (5 q), then dev without faithfulness, then test with faithfulness, as run 65.
2. Risk-sheet embeddings and risk lines for the 10-K reports.
3. Plain and agent explanations, dev then test.
4. Explanation faithfulness (Sonnet) on 25 sampled explanations per mode per split.

The cumulative metered spend is reported after each run. If the next run's estimate would take the total past $6.00, that run is not started, and the user is asked about it.

Prompt caching (answer to the user's question): the judge caches the shared CONTEXT prefix when it scores both the draft and the final answer against the same context. The text sent is unchanged, so scores stay comparable with run 65. Sonnet 5.5 cache reads cost 0.05× input; the pricing table was updated to match. Other calls are not cached: Haiku input costs $0.10/MTok, so the savings would be negligible, and their system prompts are mostly below the 512-token cache minimum or are not repeated within 5 minutes with an identical prefix.

## Consequences
- ADR 0020's per-run approval is replaced by this batch for stage 4 only.
- Spend is logged per run in runs.jsonl, and the total goes in the TASKS session log.
