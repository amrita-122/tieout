# Judge calibration (dev, hand labels vs Sonnet 5.5 judge)

n = 30 labelled (0 unlabelled). Agreement **93.3%**, Cohen's kappa 0.90.

| human ↓ / judge → | correct | incorrect | abstained |
| --- | --- | --- | --- |
| correct | 10 | 2 | 0 |
| incorrect | 0 | 8 | 0 |
| abstained | 0 | 0 | 10 |

Disagreements: #20 and #22, both human `correct` / judge `incorrect` (#22: right direction, but branded-store counts instead of total). The judge errs strict, never lenient. Sensitivity: the note on #25 says "incorrect" while its label is `correct`; read as incorrect, agreement is 90.0% (27/30). #1: the user notes the gold answer looks wrong (Upjohn spin-off completed 2020); labelled against gold.

## Faithfulness judge spot-check (dev, run 17)

10 answers (seed 22) re-judged by Sonnet 5.5 with full excerpts ($0.10): 98 claims, 93 supported, 5 unsupported.
- Hand check of all 5 unsupported: 1 correct (an opinion about Boeing), 2 strict but defensible (where a figure came from), 2 wrong (summaries of what the excerpts show, e.g. "acquisitions only in fiscal 2022", which C3/C4 support).
- Hand check of 16 random supported claims: 16/16 agree (every number appears in the context; text claims match).
- Re-judging changed the score of 3 of 10 answers (e.g. 1.0 → 0.85), so per-answer scores move by a few points between runs.
- Reading: the judge errs strict, so faithfulness is slightly understated (≈ 2 claims in 98). Differences of a few points between runs (e.g. 0.904 vs 0.907) are within judge noise.
