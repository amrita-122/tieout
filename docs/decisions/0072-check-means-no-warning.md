# ADR 0072: ✓ means no ⚠ in the shown text; hyphenated names are not negatives

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user ("fix all", approving the recommended option A of OPEN_QUESTIONS #33)

## Context
A change line was ✓ when every claim the splitter extracted verified. A number the
splitter missed (often in a hedging sentence such as "the excerpts do not quantify how
much of the $304,000,000 …") still got a ⚠ from the final sweep, so 4 of 122 ✓ lines
showed a ⚠ in their text. Separately, `parse_numbers` read "COVID-19" as −19, and the
stage-4 UI check showed explanations with "−12.800000%".

## Options
1. A: ✓ also requires no ⚠ in the rendered text (otherwise ⚠, and in agent mode a
   retry); fix the hyphen parse. Changes the ✓ definition in METRICS.md; the
   explanation rows are re-run.
2. B: keep the definition and add a UI note explaining the ⚠ on a ✓ line.

## Decision
Option A, plus the formatting fix found while tracing it.

1. `agents/loop.py` `passed`: ✓ needs no core failure, no claim with a warning, **and
   no ⚠ in `Verified.answer`**. When only the sweep flagged numbers, the retry
   feedback lists the sentences that carry the ⚠.
2. `verify/numeric.py` `parse_numbers`: a "-" directly after a letter ("COVID-19",
   "Tier-1", "S-8") is not a minus sign. With no unit it is not a quantity at all and
   is skipped; with a unit ("Tier-5%") the sign is dropped.
3. "−12.800000%": the draft copied K2's 6-decimal value (−12.760763), the verifier
   checked it against K2's stored result (rounded to −12.8) and `rewrite` kept the
   draft's 6 decimals. Now `rewrite` never writes more decimals than the target has,
   and the K2 line in the facts block shows the rounded value it is checked against.

## Consequences
- METRICS.md: the explanation ✓ definition changes. The stage-4 explanation rows (runs
  69–72) were measured under the old rule; the agent rows are re-run under this one
  (dev + test, no faithfulness) when the spend is approved.
- The hyphen and decimals fixes also touch the FinanceBench verifier. They change only
  ⚠ marks and correction formatting, not the answers the judge scores; FinanceBench
  rows are not re-run.
- Tests: `tests/test_agent_loop.py` (sweep-only ⚠ is not a pass; feedback),
  `tests/test_verify.py` (hyphen names, rewrite precision).
