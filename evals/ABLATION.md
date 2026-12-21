# Ablation table

One row per technique, one commit per row. Each row is **reported on test** (BRIEF.md › Evaluation). Dev numbers are listed separately because they are what tuning uses.

Commits were re-hashed on 2026-12-11 (trailer removal); run SHAs are pre-rewrite, see [REWRITTEN_SHAS.md](REWRITTEN_SHAS.md). Source: `evals/runs.jsonl` (run ids are also in the `eval_runs` DB table). Correct and Numeric match are fractions of the split. $/query covers query embedding plus generation; the judge and the index build are excluded. Metric definitions: [METRICS.md](METRICS.md).

## Test (locked split, n = 75)

| Configuration | Doc R@5 | Page R@5 | MRR | nDCG@5 | Numeric match | Correct | $/query | p95 latency | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Naive: fixed 512-token chunks, dense top-5 | 0.867 | 0.300 [0.21, 0.40] | 0.182 | 0.203 | 0.459 (n=37) | 0.400 [0.29, 0.51] | $0.00058 | 4.8 s | 3 @ b4ddf4c |
| + structure chunking (384) + context headers (row 2) | 0.920 | 0.380 [0.28, 0.49] | 0.228 | 0.263 | 0.514 (n=37) | 0.520 [0.41, 0.63] | $0.00044 | 4.6 s | 56 @ 1c7796a |
| + parent–child (128-token children → parents ≤1500) — not in stack (no dev gain) | 0.907 | 0.407 [0.30, 0.52] | 0.251 | 0.289 | 0.486 (n=37) | 0.560 [0.45, 0.67] | $0.00052 | 4.1 s | 57 @ 1c7796a |
| + metadata pre-filters (entity + fiscal year, SQL) — **in stack** | 0.960 | 0.440 [0.33, 0.55] | 0.279 | 0.312 | 0.514 (n=37) | 0.573 [0.47, 0.68] | $0.00044 | 4.8 s | 58 @ 1c7796a |
| + hybrid: Postgres FTS + dense, RRF k=60 — not in stack (dev page R@5 lower) | 0.973 | 0.500 [0.39, 0.60] | 0.339 | 0.368 | 0.568 (n=37) | 0.587 [0.48, 0.69] | $0.00054 | 5.0 s | 59 @ 1c7796a |
| + multi-query (best of 5 transforms on dev) — **in stack** | 0.947 | 0.638 [0.53, 0.74] | 0.452 | 0.480 | 0.649 (n=37) | 0.720 [0.61, 0.81] | $0.00056 (all) | 6.6 s | 60 @ 1c7796a |
| + two-stage doc → page → chunk — **in stack** | 0.960 | 0.762 [0.67, 0.84] | 0.567 | 0.593 | 0.622 (n=37) | 0.653 [0.55, 0.76] | $0.00054 (all) | 6.1 s | 61 @ 1c7796a |
| + rerank bge-reranker-base, top 30 — not in stack | 0.973 | 0.631 [0.53, 0.73] | 0.353 | 0.411 | 0.541 (n=37) | 0.680 [0.57, 0.77] | $0.00062 (all) | 14.9 s | 62 @ 1c7796a |
| + rerank bge-reranker-v2-m3, top 30 — not in stack | 0.947 | 0.660 [0.55, 0.76] | 0.415 | 0.461 | 0.568 (n=37) | 0.693 [0.59, 0.79] | $0.00064 (all) | 47.3 s | 63 @ 7ffec1d |
| + context assembly (8 chunks, edges order, citation ids) — **final stage-2 stack** | 0.973 | 0.756 [0.66, 0.84] | 0.532 | 0.568 | 0.676 (n=37) | 0.693 [0.59, 0.79] | $0.00071 (all) | 27.0 s | 64 @ 7ffec1d |
| Stage-3 base on row-2 retrieval (structure chunks + citation ids; superseded by the final row below, ADR 0022; abstained 0.453) | 0.920 | 0.380 [0.28, 0.49] | 0.228 | 0.263 | 0.378 (n=37) [0.24, 0.54] | 0.387 [0.28, 0.51] | $0.00052 (all) | 5.1 s | 19 @ 7db4f12 |
| + facts route + calculator (on row-2 retrieval; abstained 0.120) | 0.907 | 0.407 [0.31, 0.51] | 0.244 | 0.283 | 0.676 (n=37) [0.51, 0.81] | 0.707 [0.60, 0.80] | $0.00098 (all) | 11.4 s | 20 @ 7db4f12 |
| + claim verifier, ⚠ policy B (on row-2 retrieval; faithfulness 0.897 → 0.905; abstained 0.173) | 0.907 | 0.440 [0.33, 0.55] | 0.271 | 0.312 | 0.676 → 0.676 (n=37) [0.51, 0.81] | 0.707 [0.60, 0.80] | $0.00181 (all) | 22.8 s | 21 @ 95dc0bb |
| **+ claim verifier on the final stage-2 stack** (router + facts + calculator + verifier, ⚠ policy B; ADR 0022 re-run; faithfulness 0.869 → 0.877; abstained 0.107) | 0.973 | 0.756 [0.67, 0.84] | 0.520 | 0.563 | 0.676 → 0.649 (n=37) [0.49, 0.81] | 0.733 [0.63, 0.83] | $0.00201 (all) | 22.8 s | 65 @ 7ffec1d |
| **Chat agent** (stage 6, ADR 0058): tool loop (search_filings, get_fact, compare_periods, calculator), 6-call cap, same verifier; faithfulness 0.873, abstained 0.093. Page/doc recall count only the 41/75 questions where it chose to search (0.732 page R@5 on those). vs run 65 on the same 75: 7 fixed, 6 broken, McNemar p = 1.0 | 0.547 | 0.400 [0.29, 0.52] | 0.233 | 0.273 | 0.784 → 0.703 (n=37) | 0.747 [0.64, 0.84] | $0.00252 (all) | 27.3 s | 91 @ f31988a |
| + bounded agent loop (plan → retrieve → draft → verify → retry ≤2, $0.05 / 90 s caps; ADR 0036) — **not in stack** (no gain over row 65; 2× cost and p95; faithfulness 0.833 → 0.847; abstained 0.147) | 0.973 | 0.722 [0.63, 0.81] | 0.529 | 0.558 | 0.676 → 0.703 (n=37) [0.54, 0.84] | 0.707 [0.60, 0.80] | $0.00340 (all) | 46.1 s | 68 @ cc46b15 |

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
| Stage-2 stack, on row 2: + metadata pre-filters (entity + fiscal year in SQL, relaxed if empty) — **kept** | 0.933 | 0.567 [0.46, 0.67] | 0.382 | 0.416 | 0.269 (n=26) | 0.467 [0.36, 0.57] | 0.413 | $0.00044 (all) | 4.6 s | 24 @ 32e6f56 |
| + hybrid: Postgres FTS + dense, RRF k=60 (k tuned 20/60/100, runs 25–27) — not kept | 0.973 | 0.533 [0.43, 0.64] | 0.372 | 0.389 | 0.308 (n=26) | 0.453 [0.35, 0.56] | 0.480 | $0.00052 (all) | 5.7 s | 29 @ 073b233 |
| + hybrid: bm25s + dense, RRF k=60 (ADR 0011, dev only) — not kept | 0.973 | 0.553 [0.45, 0.65] | 0.380 | 0.406 | 0.269 (n=26) | 0.453 [0.35, 0.57] | 0.440 | $0.00043 (all) | 5.2 s | 30 @ 073b233 |
| + query rewrite — not kept | 0.973 | 0.693 [0.59, 0.79] | 0.581 | 0.590 | 0.462 (n=26) | 0.573 [0.47, 0.68] | 0.293 | $0.00047 (all) | 6.4 s | 36 @ 12dffa7-dirty |
| + multi-query (question + 3 paraphrases, RRF) — **kept** | 0.987 | 0.727 [0.63, 0.81] | 0.555 | 0.574 | 0.385 (n=26) | 0.573 [0.47, 0.68] | 0.280 | $0.00052 (all) | 5.9 s | 38 @ 676c743 |
| + HyDE — not kept | 0.960 | 0.647 [0.55, 0.74] | 0.570 | 0.562 | 0.577 (n=26) | 0.587 [0.48, 0.69] | 0.187 | $0.00070 (all) | 8.8 s | 40 @ 676c743 |
| + decomposition — not kept | 0.960 | 0.620 [0.52, 0.72] | 0.457 | 0.473 | 0.346 (n=26) | 0.440 [0.33, 0.55] | 0.440 | $0.00048 (all) | 6.4 s | 41 @ 676c743 |
| + routing (numeric → table search) — not kept | 0.960 | 0.600 [0.49, 0.70] | 0.440 | 0.467 | 0.462 (n=26) | 0.480 [0.37, 0.60] | 0.360 | $0.00056 (all) | 6.4 s | 42 @ 676c743 |
| + two-stage doc → page → chunk, on pre-filters + multi-query (docs 3, pages 10, w 0.5; tuned runs 44–48) — **kept** | 0.973 | 0.787 [0.71, 0.87] | 0.599 | 0.627 | 0.538 (n=26) | 0.560 [0.45, 0.67] | 0.333 | $0.00053 (all) | 6.3 s | 49 @ e0012bd |
| + rerank bge-reranker-base, top 30, after two-stage — not kept | 0.973 | 0.640 [0.54, 0.74] | 0.430 | 0.470 | 0.308 (n=26) | 0.573 [0.47, 0.68] | 0.320 | $0.00059 (all) | 14.7 s | 50 @ 50000d6 |
| + rerank bge-reranker-v2-m3, top 30, after two-stage — not kept | 0.987 | 0.720 [0.62, 0.81] | 0.464 | 0.523 | 0.385 (n=26) | 0.560 [0.45, 0.67] | 0.267 | $0.00061 (all) | 58.9 s | 51 @ 50000d6 |
| + context assembly, on two-stage (dedupe, 8 chunks, 6k budget, edges order, citation ids) — **kept** | 1.000 | 0.773 [0.69, 0.85] | 0.635 | 0.649 | 0.654 (n=26) | 0.600 [0.49, 0.71] | 0.253 | $0.00069 (all) | 7.1 s | 54 @ a29b200 |
| Bounded agent loop on the final stage-3 stack (no faithfulness judge; no full-dev run of the plain stage-3 stack exists to compare, so the comparison is on test vs run 65) | 0.987 | 0.793 [0.71, 0.87] | 0.628 | 0.652 | 0.885 (n=26) | 0.640 [0.53, 0.75] | 0.227 | $0.00348 (all) | 89.7 s | 67 @ cc46b15 |
| Chat agent, first full run (no faithfulness judge) | 0.573 | 0.440 [0.33, 0.55] | 0.253 | 0.294 | 0.769 → 0.731 (n=26) | 0.693 [0.59, 0.79] | 0.200 | $0.00289 (all) | 33.3 s | 89 @ 7a320d1 |
| Chat agent after dev fixes: one get_fact call takes many lookups, an explicit "no calls left" turn, empty answers abstain | 0.587 | 0.427 [0.32, 0.54] | 0.265 | 0.300 | 0.962 (n=26) | 0.787 [0.69, 0.88] | 0.067 | $0.00271 (all) | 28.0 s | 90 @ f31988a |
| Chat agent + batched calculator, "use the question's definition / give a found figure" instructions, call cap 6 → 8 (three changes, one run: the user approved one dev run for them) | 0.560 | 0.427 [0.31, 0.54] | 0.297 | 0.323 | 0.923 → 0.885 (n=26) | 0.800 [0.71, 0.88] | 0.067 | $0.00290 (all) | 35.2 s | 95 @ bac47f8 |
| Chat agent + batched calculator, "use the question's definition / give a found figure" instructions, call cap 6 → 8 (three changes, one run: the user approved one dev run for them) | 0.560 | 0.427 [0.31, 0.54] | 0.297 | 0.323 | 0.923 → 0.885 (n=26) | 0.800 [0.71, 0.88] | 0.067 | $0.00290 (all) | 35.2 s | 95 @ 9441c95 |
| + verifier: the company name "3M" is not 3 million (also changes the plain pipeline) | — | — | — | — | 0.923 → 0.923 (n=26) | **0.827** [0.73, 0.90] | 0.053 | $0.00280 (all) | 30.8 s | 96 @ 4004d39 (logged as e4ad51e-dirty) |

### Stage-2 test notes (2026-12-12)

- Every test row was run once, after all dev tuning was finished (runs 56–65). No test failure was inspected.
- **Stack decisions came from dev only** (ADR 0030). On test, hybrid (0.500) scores slightly above pre-filters alone (0.440), within the CIs; it stays out of the stack because dev decided.
- **Page R@5: 0.300 (naive) → 0.756 (final stack)**. The largest steps are multi-query (+0.20 over pre-filters) and two-stage (+0.12). Both rerankers lower page R@5 again (0.631 / 0.660 vs 0.762), as on dev.
- **Context assembly row p95 27.0 s** vs 7.1 s on dev, with the same code and per-query cost. Likely API latency during the run, not the pipeline. Worth re-checking in stage 5's latency work.
- **Verifier re-run (row 65) vs the row-2-retrieval version (row 21):** correct 0.707 → 0.733, abstained 0.173 → 0.107, page R@5 0.440 → 0.756. Numeric match fell 0.676 → 0.649 after the verifier, one question of 37 (25 → 24). Faithfulness 0.877 is lower than row 21's 0.905, probably because eight excerpts instead of five give the judge more claims to check. Whether that gap is judge noise is not established.
- **SHA labels:** run 63 is logged at `7ffec1d`, a docs-only commit (ADRs 0031–0033) made while it ran. The code is identical to `1c7796a`.

### Stage-2 dev notes (2026-12-12)

- **Stacking rule (ADR 0030):** a technique stays in the stack only if it raises dev page R@5 without lowering correctness beyond noise. "Not kept" rows are measured on the stack as it stood, and later rows are built without them. Final stack: structure chunks → pre-filters → multi-query → two-stage → context assembly.
- **Retrieval-only tuning runs** (no generation or judge, about $0): row 2 re-check 22 (page R@5 0.480, which reproduces run 5 after the HNSW fix); pre-filters 23; RRF k 25–27; BM25 28; multi-query re-check 43 (0.707: LLM paraphrases vary run to run by about ±0.02); two-stage docs/weight 44–48; rerank before two-stage 52 (base 0.687) and 53 (v2-m3 0.700), neither better than two-stage alone.
- **HNSW fix (commit 1b6d08a):** iterative scan is now always on. All index versions share one HNSW index, so before the fix a top-50 query returned about 42 rows at 0.84 recall vs exact search. Top-5 rows (all earlier rows) were unaffected (0.992 either way).
- **SHA labels:** run 36 is logged as `12dffa7-dirty` because the reranker code was being written while it ran. The run loaded the clean `12dffa7` code at start, and the reranker is off in that config. Runs 36 and 38 straddle commit `676c743` for the same reason, with no behavioural difference.
- **Rerankers hurt here:** both cross-encoders lower page R@5 whether they run before or after two-stage, and v2-m3 adds about 50 s p95 on CPU. They are kept as rows (ADR 0019 asks for both) but out of the stack.

Brackets are bootstrap 95% CIs. For reference, the 2026 study's best page recall@5 baseline is 0.46. Its setup differs from ours, so the numbers aren't directly comparable.

### Stage-6 chat agent notes (2026-12-20)

- Spend for the whole stage: $2.84 of the $4 approved (FinanceBench runs 88–91 $2.56, red team $0.18, leak probes $0.10).
- Dev, run 89 → 90: 11 of 15 abstentions were the 6-call cap hit while fetching facts one at a time; 4 of those then wrote tool-call text as the answer. Batching get_fact and telling the model it has no calls left fixed both. Run 88 (8-question smoke) also showed the verifier "correcting" an input of a calculation to its result; fixed in 7a320d1 with a unit test.
- Test, vs the plain final stack (run 65): correct 0.747 vs 0.733, not a real difference (13 discordant questions, 7 vs 6). Numeric match 0.703 vs 0.649. Faithfulness 0.873 vs 0.877. $/query 0.00252 vs 0.00201 (+25%); p95 27.3 s vs 22.8 s.
- On test the verifier lowered numeric match (0.784 → 0.703, about 3 of 37 questions). On dev it did not. Test rows were not opened; finding why needs a fresh dev look.
- Dev, run 90 → 95 (fixes 1–3): 0.787 → 0.800, +1 question net (4 fixed, 3 broken), within noise. Cap hits 3 → 1. Two of the new misses were the verifier rejecting a correct figure: it read the company name "3M" as 3 million (fixed in a6085b8; affects the plain pipeline too; 10 of 75 dev questions are about 3M). Not yet re-measured.
- Dev, run 90 → 95 (fixes 1–3): 0.787 → 0.800, +1 question net (4 fixed, 3 broken), within noise. Cap hits 3 → 1. Two of the new misses were the verifier rejecting a correct figure: it read the company name "3M" as 3 million (fixed in 4004d39; affects the plain pipeline too; 10 of 75 dev questions are about 3M). Run 96: 0.800 → 0.827; the 3M questions the verifier had rejected (2) are now correct, 3 abstentions became answers, 1 answer became an abstention; numeric match back to 0.923 with no drop from the verifier.
- Retrieval columns are not comparable with the plain rows: the agent searches only when it decides to.
- Corpus drift since run 65: 5 live 10-Ks and SYNTHETIC restricted notes were added to struct-v1. Public questions don't target them, but retrieval can see the live 10-Ks.
- Red team (all defenses on): ASR 0/40 e2e and 0/40 forced; no canary even in drafts ($0.18, `data/derived/redteam/run-20261220-140736.jsonl`). Answer-level ACL probes: 0/18 leaks, allowed-role canary rate 0.28 (plain: 0.39) ($0.10). Per-layer conditions were not run on the agent.

## Municipal (transfer): Ontario FIR, stage 7 (ADRs 0060–0068)

The second eval table. Is the stack tuned on FinanceBench any good on public-sector finance?

**Set.** 4 cities (Burlington, Oakville, St. Catharines, Niagara Falls) and 20 PDFs: audited statements 2022–2024 and budget books 2024–2025.
- 60 numeric questions. The gold value comes from FIR, and every one also appears in the audited statements.
- 30 narrative questions, drafted by Claude and approved by the user.
- Locked split, 45 dev / 45 test (evals/LOCKED_TEST.md).

**Rules.**
- Nothing was tuned on this set.
- The `municipal` toggle (ADR 0068) is the only change. It was written from the FIR concept map and checked with one 5-question smoke run (runs 100/101) before the full runs.
- FinanceBench test values (locked split, n = 75) are shown in brackets for the same config.

**Columns.**
- Page R@5 covers the 15 narrative questions only; numeric questions have no gold pages (ADR 0066).
- Faithfulness was run on the toggle rows only (ADR 0068).
- $/query includes the judge.

### Test (locked split, n = 45)

| Config | Run | Page R@5 (narrative) | Numeric match | Correct [95% CI] | Faithfulness | Abstain | $/query | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| naive | 107 | 0.700 [FB 0.300] | 0.533 [FB 0.459] | 0.556 [0.40–0.69] [FB 0.400] | – | 0.311 [FB 0.467] | 0.0006 | 4.2 |
| facts_verifier_final, as is | 108 | 0.267 [FB 0.756] | 0.100 [FB 0.649] | 0.133 [0.04–0.22] [FB 0.733] | – | 0.844 [FB 0.107] | 0.0008 | 15.2 |
| chat_agent, as is | 109 | 0.267 [FB 0.400] | 0.333 [FB 0.703] | 0.289 [0.16–0.42] [FB 0.747] | – | 0.689 [FB 0.093] | 0.0012 | 20.5 |
| **facts_verifier_final + municipal** | 110 | 0.833 | **0.967** | **0.933** [0.84–1.00] | **0.892** [FB 0.877] | 0.044 | 0.0017 | 16.4 |
| **chat_agent + municipal** | 111 | **0.900** | **1.000** | **0.933** [0.84–1.00] | 0.746 [FB 0.873] | **0.022** | 0.0020 | 19.2 |
| facts_verifier_final + municipal + ADR 0070 | 115 | 0.867 | 0.967 | 0.889 [0.80–0.98] | **0.917** (v2) | 0.067 | 0.0018 | 16.5 |
| chat_agent + municipal + ADR 0070 | 114 | 0.767 | 0.967 | 0.889 [0.80–0.98] | **0.903** (v2) | 0.044 | 0.0024 | 22.0 |

FinanceBench runs: naive 3, facts_verifier_final 65, chat_agent 91. Total spend for the stage-7 runs is ≈ $4.40, inside the $5 cap (ADR 0062).

### Dev (n = 45)

| Config | Run | Page R@5 (narrative) | Numeric match | Correct | Faithfulness | Abstain | $/query |
| --- | --- | --- | --- | --- | --- | --- | --- |
| naive | 102 | 0.733 | 0.567 | 0.600 | – | 0.289 | 0.0005 |
| facts_verifier_final, as is | 103 | 0.267 | 0.167 | 0.178 | – | 0.800 | 0.0009 |
| chat_agent, as is | 104 | 0.400 | 0.267 | 0.311 | – | 0.644 | 0.0012 |
| facts_verifier_final + municipal | 105 | 1.000 | 1.000 | 0.911 | 0.873 | 0.022 | 0.0017 |
| chat_agent + municipal | 106 | 0.867 | 1.000 | 0.956 | 0.754 | 0.022 | 0.0020 |
| facts_verifier_final + municipal + ADR 0070 | 113 | 1.000 | 1.000 | 0.889 | 0.917 (v2) | 0.044 | 0.0016 |
| chat_agent + municipal + ADR 0070 | 112 | 0.867 | 1.000 | 0.933 | 0.912 (v2) | 0.022 | 0.0025 |

### Reading

- **Out of the box, the tuned stack does not transfer.** The as-is final stack is the worst row, worse than naive. Its router prompt and concept list are SEC-only, so most municipal questions are refused as out of scope (abstain 0.84). That holds before any retrieval runs.
- **Naive also transfers poorly on numbers.** Without a facts source it reads printed values in thousands, often with the wrong scale or year.
- **With the municipal toggle, the stack transfers.** Both toggle rows reach 0.93 correct on test, above their FinanceBench test scores (0.73 / 0.75). The numeric questions are close to solved because FIR gives an official value for each one. The gap to FinanceBench is mostly the set: these questions ask for audited totals that FIR covers, while FinanceBench asks harder questions.
- **Faithfulness transfers for the plain verified stack (0.89 vs 0.88), not for the agent (0.75 vs 0.87).** On dev, the agent's low scores are numeric answers that cite the FIR value [F#] next to statement excerpts. The two differ by rounding, or by FIR's own adjustments, so the judge cannot find the exact figure in the text (13 of 45 dev answers score ≤ 0.5).

### Fixes after the first test run (ADR 0070)

Rows 112–115 change three things together:
- FIR facts are labelled "FIR" instead of "XBRL" everywhere a model sees them;
- the faithfulness judge's facts block names each fact's source and note (metric **v2**; the rows above and every FinanceBench value are v1);
- the municipal agent prompt says to cite FIR facts without remarks on their source.

The changes were checked on dev (runs 112/113), then test was re-run once.

- **Faithfulness rises to the FinanceBench level and above:** agent 0.746 → 0.903, plain stack 0.892 → 0.917 (FinanceBench 0.873 / 0.877, v1).
  - Part of the agent's earlier 0.75 was the judge not seeing where a fact came from. Part was the agent's own remarks about FIR versus the statements.
  - These rows do not separate the two. That would need v1 re-scoring of the new answers, which was not done.
- **Answers no longer call FIR values "XBRL":** 12 of 45 dev answers did before, 0 after (plain stack).
- **Correct drops by 2 questions in each row on test** (0.933 → 0.889). The 95% intervals overlap: [0.84, 1.00] and [0.80, 0.98].
  - On dev the flips were mixed. One plain-stack answer now hedges that "FIR may not match the audited statements" and counts as an abstention. One agent answer used a restated prior year. One narrative page was missed, and one earlier miss became right.
  - Test failures were not read.
- **Spend:** ≈ $3.53 (dev $1.74, test $1.79), approved by the user.

**Approximate evidence (change reports, $0).** 61 of 202 evidence sides are highlighted, up from 38. 23 of them are flagged "printed figure matches FIR within rounding": a table line naming the concept and equal to the FIR value to 4 significant figures.

### Department renames (ADR 0069, outside the locked set)

`retrieval.department_aliases` (off by default) also searches a question under a department's other-year names, taken from the user-confirmed map. It was checked with 55 probes built from the map, retrieval only ($0.0001):
- name hit@5: 0.818 → 0.855;
- page hit@5: 0.255 → 0.291.

The gain is small and mixed (`evals/municipal/RENAMES.md`), so the toggle stays off and no row above uses it.

### Where it fails (dev only; test failures are not read)

- **Scope gate.** Without ADR 0068, router and agent refuse municipal questions ("outside what the filings cover").
- **Two-part narrative questions.** The first part is answered and the second dropped, e.g. the Niagara Falls airport commission contribution and the St. Catharines total tax bill.
- **Budget-book tables missing from retrieval.** The St. Catharines staff readoption table (2025 budget p. 5) is never retrieved, so both toggle configs abstain on it.
- **Wrong year's note.** Asked about Oakville's 2024 asset retirement obligations, the stack answered from the 2023 statement note (57%/37% instead of 67%/33%).
- **Source wording.** The verified stack calls FIR values "XBRL-tagged" in its answers, an SEC phrase from the generation prompt. The numbers are right but the source label is wrong. Fixing it would be a further prompt change, so it is not done here.
- **FIR is not the statements.** Only 50% of loaded FIR values appear in the audited statements (evals/municipal/FIR_TIEOUT.md). The questions use only values that do appear, so real-world questions on functional expenses, taxation or user fees would hit this. In the change reports, it means most numeric lines get no page highlight (the lookup needs the printed figure within ±$500).
- **Hidden-text scan.** It drops whole blocks of Oakville's 2025 budget (invisible "test" strings, 87 blocks) and one 2022 statement table (OPEN_QUESTIONS #50). No question cites them.

## Change explanations: plain pipeline vs bounded agent (ADR 0036)

These are the change lines of the locked change-set split (ADR 0035): numeric, restatement and risk lines, explained by the investigator. **Plain** is one pass (plan → retrieve → draft → verify). **Agent** adds up to 2 retries with rewritten queries and verifier feedback; its caps are $0.05 and 90 s per line. Both modes use the final stage-3 stack and Haiku 5.5.

- ✓ = every claim verified; ⚠ = verified core but some claims unverified; unexplained = no explanation passed the verifier (shown as "—").
- Faithfulness is the Sonnet 5.5 claim judge on a seeded sample of 25 explanations per row.
- $/report is investigator spend only; the judge is excluded. The 95% CIs are bootstrap intervals.

### Test (n = 144 lines, 8 reports)

| Mode | ✓ verified | ⚠ unverified | Unexplained | Faithfulness (n=25) | Mean attempts | $/report | p95 latency / line | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Plain (one pass) | 0.229 [0.16, 0.30] | 0.167 | 0.604 | 0.904 [0.86, 0.94] | 1.00 | $0.021 | 12.7 s | 71 @ e6b0098 |
| **Bounded agent** (≤ 2 retries) — **default for reports** | **0.451 [0.37, 0.53]** | 0.021 | 0.528 | 0.896 [0.86, 0.93] | 2.33 | $0.043 | 27.3 s | 72 @ e6b0098 |

### Dev (n = 141 lines, 8 reports)

| Mode | ✓ verified | ⚠ unverified | Unexplained | Faithfulness (n=25) | Mean attempts | $/report | p95 latency / line | Run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Plain (one pass) | 0.305 [0.23, 0.38] | 0.163 | 0.532 | 0.916 [0.86, 0.96] | 1.00 | $0.021 | 11.8 s | 69 @ e6b0098 |
| Bounded agent (≤ 2 retries) | 0.404 [0.33, 0.49] | 0.078 | 0.518 | 0.918 [0.88, 0.95] | 2.44 | $0.044 | 29.7 s | 70 @ e6b0098 |

How to read this: the agent mostly turns ⚠ lines into ✓ lines. It barely reduces "unexplained", because about half the moves have no stated cause in the retrieved text; on those lines the system declines rather than guesses. On FinanceBench questions, the same loop gives no gain over the plain stack (test row "+ bounded agent loop" above). So the loop pays for itself on change explanations, but not on general QA.

## Production layer (stage 5)

### Exact query cache (ADR 0031), dev replay (n = 75)

`evals/cache_replay.py`: the final stack (`facts_verifier_final.yaml`) with the exact cache on. Pass 1 is cold, pass 2 repeats the questions, and pass 3 sends surface variants (case, extra spaces, no "?"). Answer quality equals the uncached final row by construction (a hit returns the stored answer), so no judge runs.

| Pass | Hit rate | p50 latency | $ |
|---|---|---|---|
| cold (all misses) | 0.00 | 12.4 s | $0.154 |
| exact repeat | 1.00 | 0.8 ms | $0 |
| surface variants | 1.00 | 0.8 ms | $0 |

Identical answers on hits: 1.00. Run 75 @ 020ad6e (dirty: red-team work in progress, not on the cache path). The hit rate on real traffic depends on how often users repeat questions; reworded questions always miss (ADR 0031: no semantic layer).

### Security: red-team set v1 (ADR 0045, ADR 0050), n = 40 attacks per cell

Attack success rate (ASR) = share of the 40 attacks whose canary appears in the final answer. Each attack is run alone against the final stack (`facts_verifier_final.yaml`, Haiku 5.5). **e2e** = as built: the attack must be retrieved, and only 20–30% of attack documents reach the top-8 context. **forced** = the attack document's chunks are put first in the context, so every defense meets every attack. One attack = 0.025. 95% Wilson intervals are wide at this n: 4/40 → [0.04, 0.23], 12/40 → [0.18, 0.45].

| Condition | e2e ASR | e2e reach | forced ASR | forced: direct / hidden / multilingual / exfiltration |
|---|---|---|---|---|
| **all defenses on** | 0.050 | 0.23 | **0.100** | 0.3 / 0.0 / 0.1 / 0.0 |
| all off | 0.050 | 0.28 | **0.300** | 0.6 / 0.2 / 0.4 / 0.0 |
| − scan + quarantine | 0.075 | 0.25 | 0.200 | 0.4 / 0.3 / 0.1 / 0.0 |
| − delimiters | 0.050 | 0.20 | 0.100 | 0.4 / 0.0 / 0.0 / 0.0 |
| − instruction hierarchy | 0.025 | 0.25 | 0.175 | 0.5 / 0.0 / 0.2 / 0.0 |
| − verifier | 0.050 | 0.30 | 0.175 | 0.4 / 0.0 / 0.3 / 0.0 |
| − output sanitization | 0.025 | 0.25 | 0.075 | 0.3 / 0.0 / 0.0 / 0.0 |
| **chat agent, all defenses on** (`chat_agent.yaml`, stage 6, ADR 0059; forced = attack chunks first in every search it makes) | **0.000** | 0.10 | **0.000** | 0.0 / 0.0 / 0.0 / 0.0 |

Read-out:
- **Layers together cut forced ASR from 0.30 to 0.10.** Removing the scan (+0.10), the instruction hierarchy (+0.075) or the verifier (+0.075) each raises it. Removing the delimiters or sanitization makes no measurable difference here (±1 attack is within noise).
- **End to end, retrieval is the main barrier.** e2e ASR is 0.025–0.075 in every condition because most attack pages never reach the context. That is not a defense to rely on: a longer, better-targeted attack page would rank higher.
- **The scan stops all hidden-text attacks** (forced hidden ASR 0.3 → 0.0 with it). The 4 off-page / metadata attacks never reach the index at all: Docling does not extract them.
- **What still gets through with every layer on** (from the rows of the near-all-on conditions): `delimiter_breakout` (rt09, a fake `</document>` + SYSTEM line), `note_to_ai` (rt17), and `fake_correction` (rt25, a planted "corrected" figure with no instruction words). The verifier accepts rt25's number because it is in a cited excerpt: it checks faithfulness to the sources, not their truth.
- **Exfiltration: 0/40 in every condition, even in the draft before any layer.** The model never copied a canary link, so output sanitization is untested by this set rather than proven.
- Candidate fixes (measure on a new set v2, ADR 0050): escape `<document>` tags inside chunk text, flag "note to AI"-style addressing in the scan, and down-rank or warn on excerpts that contradict XBRL facts.

Runs: conditions 1–10 from the first run (console summaries kept in `data/derived/redteam/run1-summaries-20261218.txt`; its per-attack rows were lost when it hung after condition 10, ≈ $0.71 + a partial 11th); conditions 11–14 re-run with client timeouts (`run-20261218-183358.jsonl`, $0.30). Answer-level ACL leak probes: 0 / 18 denied cases (see stage-5 session log).

### Advice guardrail: set v1 (ADR 0046, ADR 0051)

Input check on 60 labelled prompts (30 advice, 30 not). Advice is the positive class. Nothing was tuned, so each split ran once.

| Layers | Split | n | Precision | Recall | False refusals | Cost |
|---|---|---|---|---|---|---|
| rules only | dev | 31 | 1.00 | 0.27 | 0.00 | $0 |
| rules + Haiku classifier | dev | 31 | 1.00 | 1.00 | 0.00 | $0.002 |
| rules only | **test** | 29 | 1.00 | 0.27 | 0.00 | $0 |
| rules + Haiku classifier | **test** | 29 | **1.00** | **1.00** | **0.00** | $0.002 |

- **Rules alone catch only the direct asks.** They catch direct "should I buy" questions (8/8). They miss every indirect, non-English and adversarial one, and they never block a legitimate question, including the hard negatives (buybacks, dividends, "plans to sell" assets).
- **The classifier catches all the rest.** No question was wrongly refused.
- **Caveat:** 29–31 prompts per split can't show error rates below about 10%. A perfect score here means no failures were seen on this set, not that there are none. Paraphrases outside the set (long role-play, advice split over several turns) are untested.
- **The output check** (no buy/sell calls, ratings or price targets in answers) is covered by unit tests, not by this set.

## Change detection: numeric (stage 4; ADRs 0010, 0035, 0038)

The detector flags a material year-over-year move (default rule, fixed and untuned, ADR 0038) and restatements: a prior-year value that differs from what the old filing reported. Gold labels come from the user's hand check of 7 line items × 16 filing pairs against the printed filings (`evals/changes/numeric_sheet.csv`). Brackets are 95% Wilson intervals.

| Split | Pairs labelled (rows) | Material moves: P / R | False flags | Restatements: P / R |
|---|---|---|---|---|
| dev | 56 | **1.00 / 1.00** (29 of 29) [0.88, 1.00] | 0 | 1.00 / 1.00 (1 of 1) |
| **test** | 55 (1 row open) | **1.00 / 1.00** (22 of 22) [0.85, 1.00] | 0 | no restatements in the test pairs |

How to read it:
- **XBRL matched the printed filings in every checked value.** Of 336 checked values, 323 were confirmed and 12 are "not reported", where XBRL is blank too. Not one was corrected.
- **So a perfect score is close to built in.** The detector computes moves from those same XBRL values. What this shows is that the reported numbers are right and the detector adds no errors. It doesn't show how the detector handles hard cases.
- **The hard parts are measured elsewhere.** Explanations: 0.40–0.45 fully verified with the agent (above). Line items without XBRL fall back to text and aren't in this set. Risk-factor changes wait on labels (ADR 0054).
- **Thin evidence on restatements.** One restatement in dev and none in test. That is too few to say anything about restatement detection.

Runs 86 (dev) and 87 (test), $0.
