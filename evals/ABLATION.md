# Ablation table

One row per technique, one commit per row. Each row is **reported on test** (BRIEF.md › Evaluation). Dev numbers are listed separately because they are what tuning uses.

Source: `evals/runs.jsonl` (run ids are also in the `eval_runs` DB table). Correct and Numeric match are fractions of the split. $/query covers query embedding plus generation; the judge and the index build are excluded. Metric definitions: [METRICS.md](METRICS.md).

## Test (locked split, n = 75)

| Configuration | Doc R@5 | Page R@5 | MRR | nDCG@5 | Numeric match | Correct | $/query | p95 latency | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Naive: fixed 512-token chunks, dense top-5 | 0.867 | 0.300 [0.21, 0.40] | 0.182 | 0.203 | 0.459 (n=37) | 0.400 [0.29, 0.51] | $0.00058 | 4.8 s | 3 @ b4ddf4c |
| + structure chunking + context headers | | | | | | | | | |
| + metadata pre-filters | | | | | | | | | |
| + hybrid (full-text + dense, RRF) | | | | | | | | | |
| + query rewrite / multi-query / HyDE | | | | | | | | | |
| + rerank | | | | | | | | | |
| + doc → page → chunk | | | | | | | | | |
| + facts route + calculator + verifier | | | | | | | | | |
| + bounded agent loop | | | | | | | | | |

## Dev (n = 75)

| Configuration | Doc R@5 | Page R@5 | MRR | nDCG@5 | Numeric match | Correct | Abstained | $/query | p95 latency | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Naive | 0.880 | 0.327 [0.23, 0.43] | 0.231 | 0.249 | 0.231 (n=26) | 0.360 [0.25, 0.47] | 0.560 | $0.00061 | 5.4 s | 2 @ b4ddf4c |
| + structure chunking (384) + context headers | 0.947 | 0.493 [0.39, 0.61] | 0.325 | 0.358 | 0.269 (n=26) | 0.453 [0.35, 0.56] | 0.427 | $0.00044 | 4.4 s | 5 @ 6ab7475 |
| + parent–child (128-token children → parents ≤1500) | 0.933 | 0.413 [0.31, 0.53] | 0.321 | 0.338 | 0.269 (n=26) | 0.440 [0.32, 0.55] | 0.427 | $0.00054 | 6.0 s | 7 @ 98f872f |

Brackets are bootstrap 95% CIs. For reference, the 2026 study's best page recall@5 baseline is 0.46. Its setup differs from ours, so the numbers aren't directly comparable.
