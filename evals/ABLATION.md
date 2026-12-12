# Ablation table

One row per technique, one commit per row. Each row is **reported on test** (BRIEF.md › Evaluation). Dev numbers are listed separately because they are what tuning uses.

Commits were re-hashed on 2026-12-11 (trailer removal); run SHAs are pre-rewrite, see [REWRITTEN_SHAS.md](REWRITTEN_SHAS.md). Source: `evals/runs.jsonl` (run ids are also in the `eval_runs` DB table). Correct and Numeric match are fractions of the split. $/query covers query embedding plus generation; the judge and the index build are excluded. Metric definitions: [METRICS.md](METRICS.md).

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
| Stage-3 base on row-2 retrieval (structure chunks + citation ids; provisional, ADR 0022; abstained 0.453) | 0.920 | 0.380 [0.28, 0.49] | 0.228 | 0.263 | 0.378 (n=37) [0.24, 0.54] | 0.387 [0.28, 0.51] | $0.00052 (all) | 5.1 s | 19 @ 7db4f12 |
| + facts route + calculator (on row-2 retrieval; abstained 0.120) | 0.907 | 0.407 [0.31, 0.51] | 0.244 | 0.283 | 0.676 (n=37) [0.51, 0.81] | 0.707 [0.60, 0.80] | $0.00098 (all) | 11.4 s | 20 @ 7db4f12 |
| + claim verifier, ⚠ policy B (on row-2 retrieval; faithfulness 0.897 → 0.905; abstained 0.173) | 0.907 | 0.440 [0.33, 0.55] | 0.271 | 0.312 | 0.676 → 0.676 (n=37) [0.51, 0.81] | 0.707 [0.60, 0.80] | $0.00181 (all) | 22.8 s | 21 @ 95dc0bb |
| + bounded agent loop | | | | | | | | | |

## Dev (n = 75)

| Configuration | Doc R@5 | Page R@5 | MRR | nDCG@5 | Numeric match | Correct | Abstained | $/query | p95 latency | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Naive | 0.880 | 0.327 [0.23, 0.43] | 0.231 | 0.249 | 0.231 (n=26) | 0.360 [0.25, 0.47] | 0.560 | $0.00061 | 5.4 s | 2 @ b4ddf4c |
| + structure chunking (384) + context headers | 0.947 | 0.493 [0.39, 0.61] | 0.325 | 0.358 | 0.269 (n=26) | 0.453 [0.35, 0.56] | 0.427 | $0.00044 | 4.4 s | 5 @ 6ab7475 |
| + parent–child (128-token children → parents ≤1500) | 0.933 | 0.413 [0.31, 0.53] | 0.321 | 0.338 | 0.269 (n=26) | 0.440 [0.32, 0.55] | 0.427 | $0.00054 | 6.0 s | 7 @ 98f872f |
| Row 2 size variant: 256-token chunks (dev only) | 0.907 | 0.473 [0.37, 0.58] | 0.311 | 0.345 | 0.231 (n=26) | 0.400 [0.29, 0.51] | 0.440 | $0.00043 | 5.1 s | 8 @ 5f268b2 |
| Row 2 size variant: 512-token chunks (dev only) | 0.907 | 0.480 [0.37, 0.59] | 0.304 | 0.340 | 0.269 (n=26) | 0.427 [0.32, 0.55] | 0.453 | $0.00046 | 5.2 s | 9 @ 5f268b2 |
| Stage-3 base: row 2 + citation ids, router/verifier off (faithfulness 0.844) | 0.933 | 0.480 [0.37, 0.59] | 0.312 | 0.345 | 0.269 (n=26) | 0.387 [0.28, 0.49] | 0.493 | $0.00053 | 6.2 s | 14 @ 67f56ae |
| + facts route + calculator (router, get_fact; faithfulness 0.900) | 0.920 | 0.460 [0.35, 0.57] | 0.326 | 0.350 | **0.885 (n=26)** [0.73, 1.00] | **0.707 [0.60, 0.80]** | 0.147 | $0.00095 (all) | 10.5 s | 15 @ 0f4ead5 |
| + claim verifier (Haiku split + entailment; **buggy corrections, see run notes**; faithfulness 0.891 → 0.873) | 0.960 | 0.513 [0.41, 0.63] | 0.354 | 0.384 | 0.885 → 0.885 (n=26) | 0.653 [0.55, 0.76] | 0.227 | $0.00188 (all) | 25.0 s | 16 @ b50cfd8 |
| + claim verifier, fixed (faithfulness 0.904 → 0.907; ⚠ in 66/75 answers) | 0.920 | 0.440 [0.33, 0.55] | 0.335 | 0.353 | 0.885 → 0.885 (n=26) | 0.693 [0.59, 0.79] | 0.160 | $0.00182 (all) | 18.1 s | 17 @ 5b9a10a |
| + verifier ⚠ policy B (ADR 0027; no faithfulness pass; ⚠ in 52/75 answers) | 0.920 | 0.440 [0.33, 0.55] | 0.317 | 0.339 | 0.885 → 0.885 (n=26) | 0.653 [0.55, 0.76] | 0.187 | $0.00182 (all) | 19.2 s | 18 @ f15fe0c |

Brackets are bootstrap 95% CIs. For reference, the 2026 study's best page recall@5 baseline is 0.46. Its setup differs from ours, so the numbers aren't directly comparable.
