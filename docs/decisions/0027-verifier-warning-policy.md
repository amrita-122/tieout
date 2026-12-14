# ADR 0027: Verifier warning policy (which claims get ⚠)

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** user (OPEN_QUESTIONS #22)

## Context
Run 17 (dev): the fixed verifier put ⚠ on 66 of 75 answers. Of 97 unsupported claims, 69 cited nothing (the model's own reasoning, e.g. "gross margin isn't meaningful for a bank"), so no excerpt could ever confirm them. Some numbers that equal a cited fact were also flagged because no claim covered them. A warning on almost every answer tells the reader nothing.

## Options
1. A: keep as is; every unchecked claim gets ⚠. Strictest, noisy.
2. B: ⚠ only on numbers and cited claims; uncited reasoning is labelled instead.
3. C: prompt the generator to cite or drop every claim; likely raises abstentions (run 14).

## Decision
B.
- Numbers stay strict: no unverified number without ⚠ (ADR 0004 unchanged).
- A cited claim the excerpts don't support keeps ⚠.
- A narrative claim that cites nothing and states no number gets the new claim status `reasoning`: no ⚠, not entailment-checked, shown as "reasoning, not from the filings" in the evidence panel (stage 4). The contract allows `reasoning` only for uncited narrative claims.
- The final ⚠ sweep skips a number equal to a fact or calculation cited in the same sentence.

## Consequences
- `verify/contract.py`: new `ClaimStatus` value `reasoning` (API contract, not a DB schema change).
- `verify/verifier.py`: reasoning claims skip entailment (slightly cheaper); sweep takes the evidence.
- Offline replay on run 17: answers with ⚠ 66 → 47. The rest are mostly cited claims Haiku could not confirm ("unclear"); revisit with ADR 0026's Sonnet-entailment fallback if they stay noisy.
- Same commit: number parser no longer skips "93.86 days" / "50 basis points" (only whole-number "3-year", "4 quarters" durations) and reads "10-Ks" as a form name.
