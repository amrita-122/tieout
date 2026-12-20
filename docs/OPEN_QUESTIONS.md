# Open questions — decision queue

Items that need the user's decision. Claude adds questions here, the user answers, and the answer becomes an ADR before the item moves to Resolved.
Format: the problem, the options, Claude's recommendation, the stage where it blocks work.

## Open

- **#41. MCP setup (stage 6; blocks the MCP server).** Stage 6 needs one new dependency: the official MCP Python SDK (`mcp`, listed in BRIEF's stack). How should Claude Desktop connect?
  - *Option A (recommended):* stdio, local only. Claude Desktop starts the TieOut MCP server itself; nothing is exposed on the network. Remote HTTP access comes with the deploy stage.
  - *Option B:* stdio plus streamable HTTP served from the API now. Remote agents could connect, but there's more to secure before the deploy (stage 8).
- **#42. MCP API keys → roles (stage 6; ACL).** MCP callers get a role (public / analyst / internal) from an API key. Where do the keys live?
  - *Option A (recommended):* SHA-256 hashes → role in `.env` (`MCP_API_KEYS`). No schema change. Claude Desktop's config passes the raw key.
  - *Option B:* a new `api_keys` table (hash, role, created, revoked). A schema change beyond BRIEF's data model, but ready for many users.
- **#43. Chat turns (stage 6; guardrails).** Should chat answer follow-ups ("and the year before?") using earlier turns?
  - *Option A (recommended):* single-turn. Opening chat from a change line pre-fills the entity, period and change. This matches FinanceBench and the tested guardrail.
  - *Option B:* short multi-turn. The last 3 turns are used to rewrite a follow-up into a standalone question first. Nicer chat, but untested by the eval and the guardrail (advice split across turns). It would need a guardrail set v2.
- **#44. Chat-agent eval spend (stage 6; paid).** A dev run (75 FinanceBench questions, tuning allowed), then one locked-test run, each with the Sonnet judge, compared with the current pipeline (run 65). Estimate ≈ $1.2 per full run (≈ $0.01 per question with up to 6 tool calls, plus the judge).
  - *Option A (recommended):* up to $4 for dev, one re-run after fixes, and test. Stop and ask before going over.
  - *Option B:* dev only, up to $2; ask again before the test run.
  - Context: in stage 4 the investigator-style loop gave no gain on FinanceBench at 2× the cost (ABLATION.md). Per BRIEF, the chat agent stays only if it beats the plain pipeline.

- **#40. CI eval gate (stage 5; "CI fails on regression").** `.github/workflows/ci.yml` runs lint, types, migrations, all tests (incl. the ACL leak tests) and the web checks, with no secrets. A dev-subset eval gate needs ANTHROPIC_API_KEY and OPENAI_API_KEY as GitHub repo secrets. It would cost ≈ $0.01–0.03 per CI run, for retrieval-only page R@5 on a fixed 15-question dev subset plus the guardrail rules. It also needs a CI database with the corpus. Options:
  - A. Retrieval-only gate on a small fixture index built in CI (≈ $0.01/run for query embeddings; OpenAI secret only).
  - B. Gate against a hosted DB snapshot (needs a paid resource).
  - C. No paid gate in CI; run the gate locally before merging (`python -m tieout.index.versions gate`).
  **Recommendation:** C until the repo is pushed, then A. Adding secrets and pushing are both your call.


- **#36. Partial amendments (stage 5; affects retrieval once live filings flow in).** BRIEF: "an amendment replaces its original". Implemented exactly that (`changes/amend.py`). But many 10-K/As only add Part III (executive pay, governance), or fix one exhibit. Superseding the full 10-K with one of those removes its MD&A and financial statements from retrieval and reports.
  - *Option A (recommended):* supersede only when the amendment is complete, judged by a rule such as page count ≥ 50% of the original's, or containing Items 7 and 8. A partial amendment stays active next to its original and is never used as a comparison base.
  - *Option B:* keep BRIEF's rule as is.
- **#33. ✓ badge when the text still shows a ⚠ (stage 4; display and metric definition).** A line is ✓ when every claim the splitter extracted verifies. A number the splitter did not extract (often in a hedging sentence like "the excerpts do not quantify how much of the $304,000,000 …") still gets a ⚠ from the sweep. So 4 of 122 ✓ lines show a ⚠ in their text. Separately, `parse_numbers` reads "COVID-19" as −19.
  - *Option A (recommended):* ✓ also requires no ⚠ in the rendered text; otherwise the line is ⚠ (in agent mode, that triggers a retry). Also fix the "COVID-19"-style parse (a hyphen after a letter is not a minus sign). This changes the ✓ definition in METRICS.md. The explanation rows would need re-running (≈ $0.55 for agent on dev + test, without faithfulness) to report rates under the new rule.
  - *Option B:* keep the definition, and add a UI note explaining the ⚠ on a ✓ line.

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

- **#39 Stream /ask?** → A: progress events over SSE, then the verified answer as one event. Decided 2026-12-19, [ADR 0052](decisions/0052-ask-streams-progress.md).
- **#35 Langfuse self-hosting** → A: opt-in Compose profile `observability`. Decided 2026-12-19, [ADR 0053](decisions/0053-langfuse-opt-in-profile.md).
- **#38 Advice-guardrail set review** → approved as drafted, incl. the borderline labels. Decided 2026-12-19, [ADR 0051](decisions/0051-guardrail-set-v1-approved.md).- **#37 Red-team set review** → set v1 approved, the 4 unreachable attacks kept; run in two modes (end-to-end and attack-in-context); no split, v1 reported as measured. Decided 2026-12-17, [ADR 0050](decisions/0050-redteam-set-v1-and-modes.md).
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
