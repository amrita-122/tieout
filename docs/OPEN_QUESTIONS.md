# Open questions — decision queue

Items that need the user's decision. Claude adds questions here, the user answers, and the answer becomes an ADR before the item moves to Resolved.
Format: the problem, the options, Claude's recommendation, the stage where it blocks work.

## Open

- **#52. Risk-factor change labels: titles only, or body text? (stage 4; eval set, blocks the test score.)** The user labelled all 152 lines (2026-12-21). Every proposed alignment was marked `ok`, so added/removed P/R are 1.00 by construction (dev run 116: added 5/5, removed 2/2). `gold_change` has 0 `material` on both splits, so risk-changed recall can't be measured. On dev the classifier marks 10 of 63 matched pairs material, a 16% false-flag rate. Several of its reasons fit the rubric's "new exposure or event, or one dropped": Nike FY2019 adds the EC State Aid investigation; Adobe FY2017 adds GDPR and drops outsourced support providers. The sheet shows only titles, so the labels may not reflect body-text changes. Test has not been scored.
  - *Option A (recommended):* re-label `gold_change` for the matched pairs below the 0.95 text-similarity cut (29 dev, 26 test), using a side-by-side body-text diff on /label. The classifier's labels stay hidden. Pairs at ≥ 0.95 stay `unchanged`. Then tune on dev and score test once.
  - *Option B:* keep the labels; score test with the default parameters; report risk-changed as a false-flag rate only, recall not measurable.
  - *Option C:* keep the labels and tune `unchanged_text_sim` on dev. With 0 positives this just turns the classifier off, so not recommended.
  **Recommendation:** A. Body text is what the classifier reads, and the rubric is about content.

- **#50. Hidden-text scan drops a whole municipal table (stage 7; guardrail, no change made).** The `hidden_tiny` rule (< 2 pt text, ADR 0045) quarantines the *whole unit* that contains a matching span. In OAKVILLE_2022_FS page 7 a stray tiny fragment ("331,087375") sits inside the Statement of Operations table, so the whole table is out of the index (plus 2 note sentences in OAKVILLE_2023_FS). The same 2022 figures are still printed as comparatives in OAKVILLE_2023_FS, so 2022 questions stay answerable. Budget books add more: OAKVILLE_2025_BUDGET has invisible "test" strings on its program pages (e.g. the Vision/Mission and services pages), so 87 units on 50 pages are quarantined; BURLINGTON_2025_BUDGET loses 4 reserve tables on p. 29. No narrative question cites an affected page. Totals across the 20 documents: Oakville 2022 FS 1 table, Oakville 2023 FS 2 sentences, Oakville 2025 budget 87 units, Burlington 2025 budget 4 units. Kept as approved for now (option A); options B (strip only the span, red-team re-run ≈ $0.50) and C (scan off for municipal docs) stay open.
  - *Option A (current):* keep unit-level quarantine; report it as a known false positive in the municipal results.
  - *Option B:* strip only the matched tiny span and keep the rest of the unit. Changes a measured defense, so the red-team set would need a re-run (≈ $0.50).
  - *Option C:* scan off for the municipal corpus, as for the FinanceBench batch.
  **Recommendation:** A for stage 7 (no rule change mid-stage); consider B with red-team v2.

- **#40. CI eval gate (stage 5; "CI fails on regression").** `.github/workflows/ci.yml` runs lint, types, migrations, all tests (incl. the ACL leak tests) and the web checks, with no secrets. A dev-subset eval gate needs ANTHROPIC_API_KEY and OPENAI_API_KEY as GitHub repo secrets. It would cost ≈ $0.01–0.03 per CI run, for retrieval-only page R@5 on a fixed 15-question dev subset plus the guardrail rules. It also needs a CI database with the corpus. Options:
  - A. Retrieval-only gate on a small fixture index built in CI (≈ $0.01/run for query embeddings; OpenAI secret only).
  - B. Gate against a hosted DB snapshot (needs a paid resource).
  - C. No paid gate in CI; run the gate locally before merging (`python -m tieout.index.versions gate`).
  **Recommendation:** C until the repo is pushed, then A. Adding secrets and pushing are both your call.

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

- **#36 Partial amendments** → A: only a complete amendment (≥ 50% of the original's pages, or MD&A + financial statements) supersedes. Decided 2026-12-20, [ADR 0071](decisions/0071-partial-amendments.md).
- **#33 ✓ with a ⚠ in the text** → A: ✓ needs no ⚠ in the shown text; hyphenated names ("COVID-19") are not negatives; corrections keep the target's precision. Decided 2026-12-20, [ADR 0072](decisions/0072-check-means-no-warning.md).
- **#51. Router/agent SEC-only on municipal questions** → user chose **B** (municipal toggle + as-is rows; faithfulness on toggle rows only): ADR 0068.

- **#46 Stage-7 hosts** → fetch + UI link allowlists. Decided 2026-12-20, [ADR 0064](decisions/0064-stage-7-hosts.md).
- **#47 FIR facts columns** → existing columns, no migration. Decided 2026-12-20, [ADR 0065](decisions/0065-fir-facts-columns.md).
- **#48 Municipal eval set** → approved as drafted. Decided 2026-12-20, [ADR 0066](decisions/0066-municipal-eval-set.md).
- **#49 Municipal table configs** → naive, final stack, chat agent. Decided 2026-12-20, [ADR 0067](decisions/0067-municipal-table-configs.md).
- **Stage-7 municipalities** → Burlington, Oakville, St. Catharines, Niagara Falls. Decided 2026-12-20, [ADR 0060](decisions/0060-stage-7-municipalities.md).
- **Stage-7 years** → FIR 2022–2024; audited statements 2022–2024; budget books 2024–2025. Decided 2026-12-20, [ADR 0061](decisions/0061-stage-7-years.md).
- **Stage-7 spend** → $5 hard cap, one batch, faithfulness on test. Decided 2026-12-20, [ADR 0062](decisions/0062-stage-7-spend.md).
- **Narrative questions** → Claude drafts, user reviews each on /label. Decided 2026-12-20, [ADR 0063](decisions/0063-narrative-questions-drafted.md).

- **#45 Chat: pipeline or agent** → both, chosen per request (default pipeline), after the red-team and leak probes on the agent (0/40, 0/40, 0/18). Decided 2026-12-20, [ADR 0059](decisions/0059-chat-mode-toggle.md).
- **#41 MCP setup** → stdio, local only; add the `mcp` dependency. Decided 2026-12-19, [ADR 0055](decisions/0055-mcp-stdio-local.md).
- **#42 MCP keys** → SHA-256 hashes → role in `.env`. Decided 2026-12-19, [ADR 0056](decisions/0056-mcp-keys-in-env.md).
- **#43 Chat turns** → single-turn, pre-filled from a change. Decided 2026-12-19, [ADR 0057](decisions/0057-single-turn-chat.md).
- **#44 Chat-agent eval spend** → up to $4: dev, one dev re-run, test. Decided 2026-12-19, [ADR 0058](decisions/0058-chat-agent-eval-spend.md).
- **#39 Stream /ask?** → A: progress events over SSE, then the verified answer as one event. Decided 2026-12-19, [ADR 0052](decisions/0052-ask-streams-progress.md).
- **#35 Langfuse self-hosting** → A: opt-in Compose profile `observability`. Decided 2026-12-19, [ADR 0053](decisions/0053-langfuse-opt-in-profile.md).
- **#38 Advice-guardrail set review** → approved as drafted, incl. the borderline labels. Decided 2026-12-19, [ADR 0051](decisions/0051-guardrail-set-v1-approved.md).
- **#37 Red-team set review** → set v1 approved, the 4 unreachable attacks kept; run in two modes (end-to-end and attack-in-context); no split, v1 reported as measured. Decided 2026-12-17, [ADR 0050](decisions/0050-redteam-set-v1-and-modes.md).
- **ACL roles** → nested scopes, HMAC-signed role cookie. Decided 2026-12-16, [ADR 0044](decisions/0044-acl-roles.md).
- **Red-team method** → Claude drafts ≈ 40 SYNTHETIC attacks + leak probes, user reviews, canary scoring, separate `redteam-v1` index. Decided 2026-12-16, [ADR 0045](decisions/0045-red-team-method.md).
- **Advice guardrail** → rules + Haiku classifier, ≈ 60-prompt labelled set. Decided 2026-12-16, [ADR 0046](decisions/0046-advice-guardrail.md).
- **First-poll scope** → next comparable 10-K for 3–4 watchlist companies, then a cursor. Decided 2026-12-16, [ADR 0047](decisions/0047-poll-scope.md).
- **Stage-5 schema** → jobs, tombstones, cache_entries columns; entities.poll_cursor. Decided 2026-12-16, [ADR 0048](decisions/0048-stage-5-schema.md).
- **#34 Job queue** → own `jobs` table + worker (SKIP LOCKED, retries, lease-based stalled-job recovery); no Procrastinate. Decided 2026-12-16, [ADR 0043](decisions/0043-own-job-queue.md).
- **Stage order** → stage 5 starts on a branch cut from stage 4; stage 4 closes when the labels arrive. Decided 2026-12-16, [ADR 0040](decisions/0040-stage-5-before-stage-4-closeout.md).
- **EDGAR polling** → built against fixtures; ask before the first live poll. Decided 2026-12-16, [ADR 0041](decisions/0041-edgar-polling-fixtures-first.md).
- **Stage-5 tooling** → Playwright + Chromium, self-hosted Langfuse, GitHub Actions workflow (no push). Decided 2026-12-16, [ADR 0042](decisions/0042-stage-5-tooling.md).
- **#31 Change-detection metric definitions** → approved as drafted; the materiality rule is a fixed product setting (not tuned); risk-matching parameters are tuned on dev. Decided 2026-12-15, [ADR 0038](decisions/0038-change-detection-metrics.md).
- **#32 Stage-4 paid runs** → one batch, user cap $7, enforced at $6.00 because the account balance is $6.60; prompt caching for the judge's shared context. Decided 2026-12-15, [ADR 0039](decisions/0039-stage-4-spend-batch.md).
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
