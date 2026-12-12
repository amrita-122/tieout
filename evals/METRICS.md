# Metric definitions

Code: `src/tieout/evals/metrics.py`. Keep this file and that code in sync. Changing a definition is gated: ask first and record an ADR.

## Retrieval (page level)
A retrieved chunk is **relevant** when its (document, 0-based page) is one of the question's gold evidence pages. FinanceBench pages are 0-based PyMuPDF indices; see `financebench/README.md`. Each metric is computed per question, then averaged.

| Metric | Definition |
| --- | --- |
| doc recall@k | Share of the gold documents that appear among the top-k chunks |
| page recall@k | Share of the gold pages that appear among the top-k chunks |
| precision@k | Share of the top-k chunks that sit on a gold page |
| MRR | 1 / rank of the first relevant chunk (0 if none) |
| nDCG@k | Binary relevance. A gold page counts once, at its first occurrence. Ideal = min(k, number of gold pages) |

## Answers
- **Numeric match** applies only to questions whose gold answer is short (≤ 60 characters) and contains a number. n is reported with every result. The first number in the gold answer is the target. An answer matches if any number in it equals the target within half a unit of the last digit shown by the less precise of the two numbers.
  - **Scale words:** a scale word (thousand/million/billion) in the answer lets gold be read at that scale. So "$1.58 billion" matches gold "$1577.00" when the question asks for USD millions.
  - **Percentages:** these may also appear as fractions, so 12.5% matches 0.125.
  - **Signs:** magnitudes are compared, because "a decrease of 5%" and "−5%" mean the same.
  - **Known leniency:** a coarse answer can match. "$1.6 billion" matches 1577 million (±50M). This follows the brief's rounding rule.
- **Correct (LLM judge):** Sonnet 5.5 assigns each answer one of three labels, using the rubric in `src/tieout/evals/judge.py`:
  - **correct:** agrees with the gold answer;
  - **incorrect:** contradicts it or gives a different number;
  - **abstained:** says it could not find or cannot answer.

  The judge is not calibrated until stage 3, when it is checked against 30 hand labels. Until then, read correctness alongside numeric match.
- **Abstained:** share of questions the judge labelled abstained.

## Uncertainty
95% bootstrap confidence intervals (2,000 resamples, seed 0) are reported for page recall@5, numeric match and correct. With n=75 per split, differences smaller than the interval are noise. Don't claim them.

## Cost and latency
- **$/query** = query embedding + generation. It excludes judge calls and the one-off index build, which are reported separately as `usd_judge_total` and `usd_index_build`.
- **Latency** = wall time per question for embed, retrieve and generate, excluding the judge. Reported as p50 and p95. Runs use parallel workers, so latency includes some contention, and comparisons are fair only at the same worker count.
- **Prices:** listed in `src/tieout/llm/pricing.py`.

## Stage 3 additions (ADR 0025)
- **Faithfulness** (opt-in, `judge.faithfulness: true`): Sonnet 5.5 splits the answer into atomic claims and labels each supported / unsupported against the context the pipeline showed (facts block + retrieved excerpts). Per answer: supported / total claims. Answers with no claims (abstentions, refusals) are excluded; `faithfulness_n` counts the scored answers. `faithfulness_draft` scores the pre-verifier draft of the same run. Code: `src/tieout/evals/faithfulness.py`. Not calibrated by the correctness labels.
- **Numeric match before verifier**: the numeric-match metric above, applied to the pre-verifier draft (`info["draft"]`) of the same run.
- **$/query (all)** (`usd_per_query_all`): every pipeline-side call per query (router, verifier, query transforms, embedding, generation); judge calls and the index build are excluded. `usd_per_query` keeps its definition above.
