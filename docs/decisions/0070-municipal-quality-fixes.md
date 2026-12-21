# ADR 0070: Municipal quality fixes (faithfulness context, FIR source label, approximate evidence)

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user ("do 1,2,3"; budget ≈ $2.50 approved with it)

## Context
The stage-7 table left three weak spots:
- The agent's faithfulness on municipal data is 0.75, against 0.87 on FinanceBench.
- Answers call FIR values "XBRL-tagged".
- Municipal change reports highlight only 38 of 202 evidence sides.

On dev, part of the faithfulness drop was measurement. The judge's facts block showed
"TangibleCapitalAssets 2023-12-31: 833138470 CAD" with no source and no label. A correct
answer that said "this is the FIR figure for net book value" therefore scored 0.25.

## Decision
1. **Faithfulness context v2** (an eval metric change).
   - Each fact line in the judge's context now names its source (XBRL or FIR, tag,
     accession) and the concept's note.
   - Logged as `judge.faithfulness_context: v2`. Rows without it are v1.
   - FinanceBench rows stay v1 until re-scored (not done: ≈ $2–3). The FinanceBench
     comparison in the municipal table is therefore marked v1.
   - **Municipal agent prompt:** one added instruction. Cite [F#] FIR facts as they are,
     with no remarks on how they were reported or how they compare with the statements.
     The company prompt is byte-identical.
2. **Source label** (a bug fix). `FactRef.source` is "FIR" for FIR facts and "XBRL"
   otherwise. It is used wherever a fact line is shown to a model: verified stack, chat
   agent, investigator, verifier. Company fact lines are byte-identical.
3. **Approximate evidence** (CAD only). This applies when no printed figure equals the FIR
   value to the dollar (±0.5 of the last printed digit).
   - `locate` accepts a table cell on a line whose label names the concept and that equals
     the value to 4 significant figures (at least $500). This is the eval set's tie-out
     precision.
   - The side is flagged `approx`, and the evidence view says "printed figure matches FIR
     within rounding".

## Consequences
- The 8 municipal reports were rebuilt: 61 of 202 sides highlighted (was 38), 23 of them
  approximate.
- Dev runs check fixes 1–2; test is re-run once for the two toggle rows, which are
  reported as new rows next to runs 110/111.
