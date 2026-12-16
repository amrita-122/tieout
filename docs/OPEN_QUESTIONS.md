# Open questions — decision queue

Items that need the user's decision. Claude adds questions here, the user answers, and the answer becomes an ADR before the item moves to Resolved.
Format: the problem, the options, Claude's recommendation, the stage where it blocks work.

## Open

- **#31. Change-detection metric definitions (stage 4; blocks reporting).** Drafted in `evals/METRICS.md` › Stage 4 additions, marked *proposed*. One deviation from the approved plan: the plan said the materiality threshold is "tuned on dev", but gold "material move" labels are derived from your checked values with the same rule the detector uses. Tuning the rule would move gold and prediction together, so it can't be tuned against the labels. The metric therefore measures whether XBRL-based detection reproduces what the filing text shows, and the rule (±10%, $10M / $0.05 per share floor) stays a product setting. Risk-matching thresholds (w, threshold, unchanged cut) can still be tuned on the dev risk labels.
  - *Option A (recommended):* approve the definitions as drafted.
  - *Option B:* define gold materiality independently (you label "material: yes/no" per row from your own judgement). The rule could then be tuned on dev, but labelling takes more effort and the labels are subjective.
- **#32. Stage-4 paid runs (blocks step 8).** Estimated ≈ $5.9 in total, above the plan's $3–4:
  - FinanceBench agent: smoke (5 q) ≈ $0.05; dev, no faithfulness ≈ $0.5; test, with faithfulness (like run 65) ≈ $2.1;
  - risk lines for the 15 10-K reports, including the risk sheet's embeddings: ≈ $0.07;
  - explanations, plain and agent, dev and test (≈ 265 change lines): ≈ $1.5;
  - explanation faithfulness, Sonnet on 25 sampled explanations per mode per split: ≈ $1.7.
  - *Option A (recommended):* one stage-4 batch with a hard cap of $7 (like ADR 0028), run in the order above; dev before test; I report after each run and stop at the cap.
  - *Option B:* approve each run separately (ADR 0020).
  - *Option C:* the same batch without explanation faithfulness (≈ $4.2), reporting only ✓/⚠/— rates and cost.

## Parked (revisit after stage 4)
Not decided; parked by the user on 2026-12-15. Each needs the user's approval (and an ADR) before any code or paid run. If either changes the final retrieval or generation stack, re-run the verifier test row (as run 65) and stage 4's agent-vs-pipeline row.

- **P1. Rerank, then spread across pages.**
  - *Problem:* both rerankers lowered page R@5 (dev 0.787 → 0.640 / 0.720; test 0.762 → 0.631 / 0.660). Correctness did not fall (dev 0.560 → 0.573 / 0.560; test 0.653 → 0.680 / 0.693).
  - *Dev-only analysis (runs 49–53):*
    - Rerank after two-stage re-sorts by chunk score (`retrieval/rerank.py`), undoing two-stage's one-chunk-per-page order (`retrieval/two_stage.py`). Distinct pages in the top 5 fell 5.00 → 3.80 (base) / 3.97 (m3). 12 of run 50's 15 lost questions had repeated pages in the top 5.
    - Rerank before two-stage mixes scales: the top 30 get sigmoid scores (0–1), hits 31–50 keep RRF scores (≈0.02–0.06), and `second_weight` was tuned on the RRF scale.
    - The rerankers prefer prose to markdown tables (12 of 15 lost gold chunks were tables) and don't tell periods apart (JPM Q2 three-month vs year-to-date).
    - Page R@5 overstates the harm: reranked "misses" were still answered correctly 41–42% of the time vs ≈25% in other rows (another page often holds the answer).
    - Ruled out: truncation (0 of 375 pairs over 512 tokens).
  - *Option A (recommended):* new toggle `retrieval.rerank.then_diversify`. Rerank the whole candidate pool (`top_n` = `candidates`, no mixed scales), then run `doc_page_chunk` on cross-encoder scores; tune `second_weight` on dev. Retrieval-only dev run ≈ a few cents (multi-query calls; rerank is local/cached). Enters the stack only under ADR 0030.
  - *Option B:* leave reranking out; document the analysis in `evals/ABLATION.md`.
  - *Optional extra (eval change, needs ADR):* a distinct-pages page R@5 reported next to the current metric.
- **P2. Opus 5.5 as the generator.**
  - *Problem:* on the final stack (dev run 54) the gold page was in context for 69/75 questions, yet 17 abstained and 10 were wrong. The answer step is now the bottleneck.
  - *Option A (recommended):* one dev ablation row with `generation.model: claude-opus-5-5` (≈40× Haiku per token, ≈ $2.50–3 per 75-question dev run incl. judge; slower). Needs an ADR (model choice, CLAUDE.md gate) and spend approval (ADR 0020).
  - *Do first (free, dev only):* check the 17 gold-in-context abstentions: strict cite-or-abstain prompt vs broken table chunks (e.g. PAYPAL_2022_10K p.61 balance-sheet chunk has "Current liabilities:" with no line items) vs the model. Fixing chunks or the prompt may be cheaper than Opus.

## Resolved
- **Stage-4 dependencies** → langgraph, fastapi, uvicorn, scipy (explicit); web: Vite + React + TS + react-router + vitest; evidence pages as pypdfium2 PNG renders with CSS highlight boxes (no react-pdf). Decided 2026-12-15, [ADR 0034](decisions/0034-stage-4-dependencies.md).
- **Change-report scope + eval set** → reports only where the previous comparable filing is in the corpus (15 10-K pairs + JPM 10-Q pair); split by company 5/5, locked; ~100 hand-checked numeric rows; risk-factor labels on 4 pairs. Decided 2026-12-15, [ADR 0035](decisions/0035-change-eval-set.md).
- **Agent measurement** → FinanceBench agent row vs run 65, plus plain vs agent explanations on the change set (≈ $3–4, each run approved). Decided 2026-12-15, [ADR 0036](decisions/0036-agent-measurement.md).
- **`changes` table** → brief columns + `evidence jsonb`, `meta jsonb`, `created_at`; risk items in derived JSONL. Decided 2026-12-15, [ADR 0037](decisions/0037-changes-table-columns.md).
- **Semantic cache** → exact normalized-query cache keyed on query + entity + period + acl_scope + index_version; no semantic layer for now. Decided 2026-12-12, [ADR 0031](decisions/0031-exact-query-cache.md).
- **Risk factors in 10-Qs** → risk-factor diffs and their eval cover 10-K → 10-K only; 10-Qs keep numeric diffs. Decided 2026-12-12, [ADR 0032](decisions/0032-risk-factors-10k-only.md).
- **pgvector on RDS** → pgvector ≥ 0.8 locally; confirm RDS support before stage 8; fallback higher ef_search / over-fetch. Decided 2026-12-12, [ADR 0033](decisions/0033-pgvector-version-on-rds.md).
- **Stage-2 spend** → one batch, $10 hard cap. Decided 2026-12-12, [ADR 0028](decisions/0028-stage-2-batch-spend.md).
- **Ulta fiscal-year label** → keep FY2023 (the dev-only check showed FinanceBench uses the end-year convention; no change). Decided 2026-12-12, [ADR 0029](decisions/0029-ulta-fiscal-period-fix.md).
- **Stage-2 ablation method** → 5 transforms on dev, best on test; stack only dev winners; retrieval-only k tuning; both rerankers. Decided 2026-12-12, [ADR 0030](decisions/0030-stage-2-ablation-method.md).
- **Verifier ⚠ policy** → B: ⚠ on numbers and cited claims; uncited reasoning labelled `reasoning`; sweep accepts numbers equal to a cited fact. Decided 2026-12-12, [ADR 0027](decisions/0027-verifier-warning-policy.md).
- **Stage-3 close** → run base, facts route and verifier rows on test now on row-2 retrieval (≈ $3.80, faithfulness on the verifier row); rerun the verifier row on the final retrieval config after stage 2. Decided 2026-12-12.
- **Faithfulness** → eval-side Sonnet claim judge; plus `numeric_match_before_verifier`, `usd_per_query_all`. Decided 2026-12-12, [ADR 0025](decisions/0025-faithfulness-metric.md).
- **Verifier models** → Haiku 5.5 for claim split + batched entailment; numbers checked in code. Decided 2026-12-12, [ADR 0026](decisions/0026-verifier-models.md).
- **Stage-3 dev runs** → approved: three rows + smokes, with faithfulness (≈ $1.40). Decided 2026-12-12 (session log).
- **Brief cleanups** → fix the source claude.ai doc now (stray "BM25", empty byline, cut-off sentence); README notes the FinanceBench CC-BY-NC 4.0 licence. Decided 2026-12-12.
- **Local tooling** → install Node LTS (Homebrew); psql via `docker compose exec`. Decided 2026-12-12.
- **Facts columns** → brief columns + period_start/period_end/form/accession_no/fy/fp/frame, nullable document_id, unique on (entity, concept, period, unit, accession). Decided 2026-12-11, [ADR 0023](decisions/0023-facts-table-columns.md).
- **First SEC requests** → ~33 requests (company_tickers + companyfacts per company), ≤5/s, cached. Decided 2026-12-11, [ADR 0024](decisions/0024-first-sec-requests.md).
- **Stage order** → start stage 3 before the remaining stage-2 retrieval rows, on row-2 retrieval; verifier test row re-run on the final retrieval config. Decided 2026-12-11, [ADR 0022](decisions/0022-stage-3-before-stage-2-retrieval-rows.md).
- **FTS text** → index context header + content. Decided 2026-12-08, [ADR 0021](decisions/0021-fts-indexes-context-header.md).
- **Injection quarantine** → JSONL under `data/derived/quarantine/`, simple regex rules; revisit in stage 5. Decided 2026-12-08, [ADR 0017](decisions/0017-quarantine-jsonl.md).
- **Table metadata** → new `chunks.meta jsonb`. Decided 2026-12-08, [ADR 0018](decisions/0018-chunks-meta-jsonb.md).
- **Retrieval deps** → sentence-transformers (both bge rerankers as separate rows, CPU torch, HF_HOME cache) + bm25s eval-only. Decided 2026-12-08, [ADR 0019](decisions/0019-reranker-and-bm25-deps.md).
- **Stage-2 eval spend** → ask before every paid run. Decided 2026-12-08, [ADR 0020](decisions/0020-eval-spend-ask-per-run.md).
- **Docling dependency** → add `docling`, OCR off, accurate TableFormer; pypdfium2 for page renders. Decided 2026-12-08, [ADR 0014](decisions/0014-docling-parser.md).
- **Data-model gaps** → add `chunks.bbox jsonb`, `chunks.parent_id`, `pages.render_path`. Decided 2026-12-08, [ADR 0015](decisions/0015-stage-2-schema-additions.md).
- **Docling parse time** → cache Docling JSON by raw_hash in `data/derived/`, resumable batch. Decided 2026-12-08, [ADR 0016](decisions/0016-docling-parse-cache.md).
- **LLM provider** → Anthropic: Haiku 5.5 generates, Sonnet 5.5 judges. Decided 2026-12-07, [ADR 0007](decisions/0007-llm-provider-anthropic.md).
- **Stage order** → change report before production layer. Decided 2026-12-07, [ADR 0008](decisions/0008-stage-order-report-before-production.md).
- **Pages for HTML filings** → render to PDF with headless Chromium. Decided 2026-12-07, [ADR 0009](decisions/0009-html-filings-rendered-to-pdf.md).
- **Numeric-change ground truth** → a hand-labelled subset. Decided 2026-12-07, [ADR 0010](decisions/0010-hand-labelled-numeric-change-set.md).
- **Lexical search** → FTS ships, with a BM25 ablation row. Decided 2026-12-07, [ADR 0011](decisions/0011-fts-with-bm25-ablation.md).
- **Stage-1 dependencies** → approved list; PyMuPDF kept for the baseline only (AGPL). Decided 2026-12-07, [ADR 0012](decisions/0012-stage-1-dependencies.md).
- **MVP line** → the end of stage 4. Confirmed by the user 2026-12-07.
- **SEC User-Agent** → the user approved using their name/email. The user sets it in `.env` as `SEC_USER_AGENT` (gitignored, never committed or logged). Decided 2026-12-07.
- **FinanceBench split** → 50/50 (75/75), stratified by question type, split by question, locked by hash. Decided 2026-12-07, [ADR 0013](decisions/0013-financebench-split.md).
