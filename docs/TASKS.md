# TieOut — Tasks

Live build plan. Stage order follows [ADR 0008](decisions/0008-stage-order-report-before-production.md): the change report comes before the production layer.

Each task is ticked only when its check passes. Anything that hits the decision gate in CLAUDE.md goes to OPEN_QUESTIONS first.

**Current stage:** 8 (Deploy), not started. Stages 1–3 and 5–7 are done; stage 4 is open only for the risk-factor scores (ADR 0054).

## Stage 1 — Eval harness + naive baseline
Status: **done** (2026-12-07). Row 1 is in `evals/ABLATION.md`.

- [x] Repo setup:
  - [x] `uv init` with Python 3.12 pinned
  - [x] ruff + mypy + pytest
  - [x] `docker-compose.yml` with Postgres 17 + pgvector 0.8.7
  - [x] Alembic (migration `stage 1 core tables`)
  - [x] `.env.example`
- [x] Get the user's approval for the initial dependency list (ADR 0012).
- [x] Download FinanceBench (questions + 84 PDFs) to `data/raw/financebench/`, with a manifest recording URL, date and SHA-256.
- [x] Usable-count check: 150/150 usable, and evidence pages are 0-based (`evals/financebench/README.md`).
- [x] Stratified dev/test split by question type, 75/75 (ADR 0013):
  - [x] write the split file
  - [x] record its SHA-256 in `evals/LOCKED_TEST.md`
  - [x] add a test that fails if the split changes
- [x] Metrics code (definitions in `evals/METRICS.md`):
  - [x] doc/page recall@k, precision@k, MRR, nDCG@k (unit-tested)
  - [x] numeric match with tolerance rules (unit-tested)
  - [x] LLM-judge correctness (Sonnet 5.5).
  - [x] cost and latency capture.
- [x] `eval_runs` results table:
  - [x] migration applied
  - [x] writer (DB + `evals/runs.jsonl`) verified on a real run
- [x] LLM provider interface + Anthropic implementation, with cost accounting.
- [x] Naive pipeline:
  - [x] PyMuPDF text
  - [x] fixed 512-token chunks, cut within each page
  - [x] text-embedding-3-small
  - [x] pgvector dense top-5 (DB test passes)
  - [x] simple prompt (Haiku 5.5)

- [x] Single command runs the eval end to end: `uv run python -m tieout.evals.run --config configs/naive.yaml --split dev`.

**Done when:** row 1 of the ablation table is filled from a single command (dev first, then one test run).

## Stage 2 — Ingestion + retrieval engine
Status: **done** (2026-12-12; branch `stage-2-ingestion-retrieval`). Test rows 56–64 in `evals/ABLATION.md`; final stack: structure chunks → pre-filters → multi-query → two-stage → context assembly (page R@5 0.300 → 0.756 on test).

Ingestion:
- [x] Stage-2 schema migration (`68fcf182851b`):
  - [x] entities, documents, pages, chunks (created in stage 1)
  - [x] index_versions (stage 1), concept_aliases
  - [x] `chunks.bbox`, `chunks.parent_id`, `pages.render_path` (ADR 0015)
- [x] Fetch with raw_hash and skip-on-same-hash (`ingest/fetch.py`: allowlisted hosts, per-host rate limit, raw files never overwritten).
- [x] Docling parse with page numbers (ADR 0014). Cache parsed output by raw_hash (ADR 0016). `ingest/parse.py`, resumable batch.
- [x] Store Docling bounding boxes for evidence highlights.
- [x] Clean (`ingest/clean.py`):
  - [x] page furniture
  - [x] HTML junk
  - [x] unicode, ligatures, hyphens
  - [x] number normalization with scale metadata
  - [x] TOC/index page removal
- [x] Dedupe by page_hash (within a document; re-uploads caught by raw_hash).
- [x] Section paths from headings (`ingest/structure.py`).
- [x] Tables as units (`ingest/tables.py`):
  - [x] row-group splits with repeated headers
  - [x] caption, units/scale and period columns as metadata
- [x] Full metadata on every document and chunk.
- [x] Injection scan + quarantine (ADR 0017, `ingest/scan.py`). The scan only, using a simple rule set; red-team evaluation comes in stage 5.
- [x] Check: every FinanceBench doc ingests with pages intact, a 20-table header spot check passes, and a re-run is a no-op.

Retrieval (one config toggle + one ablation row + one commit each, tuned on dev):
- [x] Structure-aware chunking + context headers. Dev run 5, test run 56.
- [x] Parent–child retrieval. Dev run 7 (no gain, left out of the stack), test run 57.
- [x] Metadata pre-filters (SQL), using pgvector iterative index scans. Dev run 24, test run 58. Kept. (Iterative scan now always on: commit 1b6d08a, ADR 0033.)
- [x] Postgres FTS + dense hybrid with RRF (k=60, tuned on dev: runs 25–27). Dev run 29, test run 59. Not kept (lower dev page R@5).
- [x] Offline BM25 (`bm25s`) vs FTS ablation row on dev (ADR 0011). Dev run 30: page R@5 0.553 vs FTS 0.533, both below pre-filters alone.
- [x] Query transformation: rewrite, multi-query, HyDE, decomposition, routing. Dev runs 36/38/40/41/42; multi-query best (kept), test run 60.
- [x] Two-stage doc → page → chunk (tuned runs 44–48). Dev run 49, test run 61. Kept.
- [x] Rerank with bge-reranker (CPU) over the top 30–50, keeping 5–8. Base: dev run 50, test run 62; v2-m3: dev run 51, test run 63. Both lower page R@5 (also when run before two-stage, runs 52–53). Not kept.
- [x] Context assembly (dev run 54, test run 64; kept):
  - [x] dedupe
  - [x] parent expansion (code in place; inactive on the final stack because parent–child was left out)
  - [x] ordering (edges)
  - [x] token budget (6,000)
  - [x] citation IDs
  - [x] delimiters

**Done when:** every stage can be toggled by config, and the ablation table has one row per technique on test.

## Stage 3 — Facts + verifier
Status: **done** (2026-12-12; branch `stage-3-facts-verifier`, cut from stage 2; ADR 0022). Test rows 19–21 in `evals/ABLATION.md`, on row-2 retrieval (provisional until stage 2 ends).

Carried over: ~~re-run the verifier test row on the final retrieval config after stage 2 (ADR 0022)~~ done 2026-12-12, run 65 (correct 0.733); the "reasoning, not from the filings" label in the evidence UI (stage 4, ADR 0027).

- [x] Facts table migration (`4c1f00124a9c`, ADR 0023). XBRL companyfacts loader with rate limiting and caching (`facts/xbrl.py`, ADR 0024).
- [x] Concept alias map, hand-maintained and tested (`facts/aliases.py`, 31 concepts / 57 tags, mirrored into `concept_aliases`).
- [x] Period normalization (`facts/periods.py`):
  - [x] 3-month vs YTD durations
  - [x] instant vs duration facts
  - [x] non-calendar fiscal years
- [x] `get_fact` tool returning value + provenance, or not_found (`facts/tools.py`).
- [x] `calculator` tool (Python, no LLM math) returning the result + the formula used (`facts/tools.py`).
- [x] Router (`pipelines/router.py`; one Haiku call → validated plan; code-only tests; dev row pending OQ #21):
  - narrative → retrieval
  - numeric → facts + calculator
  - multi-period/multi-entity → decompose
  - advice → refuse
  - out of scope → abstain
- [x] Claim verifier (`verify/verifier.py`, `verify/numeric.py`; offline tests; dev row pending OQ #21):
  - [x] atomic claim split
  - [x] numeric/comparative recompute with tolerance
  - [x] narrative entailment judge (batched per answer; model pending OQ #5)
  - [x] citation check
  - [x] abstain rule
- [x] Structured output contract (Pydantic, `verify/contract.py`; rejects an unverified number without ⚠).
- [x] Judge calibration (`evals/judge_calibration/RESULTS.md`):
  - [x] the user hand-labels 30 answers
  - [x] report the agreement rate: 93.3%, kappa 0.90 (90.0% if #25 is read by its note); faithfulness judge spot-checked (errs strict)
- [x] Measure verifier cost/latency (run 17): ≈ $0.064 per 75 q (split + batched entailment, one call each), p95 10.5 → 18.1 s. Already batched.

**Done when:** the verifier row is in the ablation table; numeric match and faithfulness are reported before and after the verifier on test; no unverified number is shown without ⚠.

## Stage 4 — Change report + investigator agent + evidence UI
Status: **in progress**: only the risk-factor scores are open (labels pending; ADR 0054). Branch `stage-4-change-report`; plan decisions ADRs 0034–0037, 2026-12-15.

- [x] `changes` table migration (`702513bff1be`, ADR 0037). Deps added: langgraph, fastapi, uvicorn, scipy (ADR 0034).
- [x] Comparable-filing rule (same form + period type; an amendment replaces its original). `changes/comparable.py`; 16 consecutive pairs in the corpus.
- [x] Numeric diffs (`changes/numeric.py`, value locator `changes/locate.py`; materiality rule fixed, untuned, ADR 0038; dev P/R 1.0, so nothing to tune):
  - [x] YoY same-period comparison
  - [x] materiality threshold (±10% + absolute floor, configurable; defaults, untuned)
- [x] Restatement detection: same (entity, concept, period) with a new value (relative tolerance 0.05%).
- [ ] Risk-factor splitting and matching (`changes/risk.py`; thresholds tuned once dev labels exist):
  - [x] Item 1A items (headings + one-sentence risk-worded title paragraphs; categories kept as metadata)
  - [x] embedding + title similarity, Hungarian matching (scipy)
  - [x] LLM classification of low-similarity pairs (Haiku, cached; near-identical text = unchanged by rule)
  - [x] 10-K → 10-K only (ADR 0032)
- [ ] Planted-change eval set (ADRs 0010, 0035): 15 consecutive 10-K pairs (10 companies) + JPM 10-Q pair, split by company 5/5:
  - [x] Claude drafts candidate numeric changes and restatements (`evals/changes/numeric_sheet.csv`, 112 rows; instructions in `evals/changes/README.md`)
  - [x] the **user hand-checks about 100** against the filing text (111 of 112 rows, 2026-12-19; 0 corrections to XBRL). Scored: dev P/R 1.00 (29/29), test P/R 1.00 (22/22), runs 86–87, ABLATION.md
  - [ ] risk-factor changes are hand-labelled
  - [ ] XBRL auto-labels are kept as regression tests only
- [x] Investigator LangGraph graph (`agents/loop.py` generic loop, `agents/investigator.py` change nodes, `pipelines/agent.py` FinanceBench adapter, `configs/agent_investigator.yaml`):
  - [x] plan → retrieve → draft → verify → decide
  - [x] caps: 2 retries, $ budget per run (private tee meter), timeout
- [x] Measure the agent vs the plain pipeline (ADR 0036): FinanceBench row vs run 65, and plain vs agent explanations on the change set (runs 67–72; ABLATION.md).
- [x] REST endpoints (`api/app.py`; ACL = SQL pre-filter on documents.acl_scope, role fixed to public until stage 5):
  - [x] /entities
  - [x] /entities/{id}/documents
  - [x] /documents/{id}/changes
  - [x] /changes/{id}/evidence
  - [x] /pages/{id} (+ /pages/{id}/image: pypdfium2 PNG, cached, raw_hash-checked; fills pages.render_path)
- [x] Frontend setup:
  - [x] React + TS in `web/` (Vite, react-router, vitest; ADR 0034)
  - [x] page viewer: pypdfium2 PNG renders + CSS highlight boxes (ADR 0034)
- [x] UI: watchlist page, change report page with badges, and the evidence view (side-by-side pages, highlights, explanation, citations). Clicked through in headless Chromium 2026-12-19 on the live Corning FY2023 report: watchlist → report (13 numbers, badges) → gross-profit evidence (5 claims ✓, both pages load with the table highlighted), no console errors. Cosmetic: percentages print as "−12.800000%"; the page caption repeats the filing title.
- [x] UI output sanitization: no remote images, and links only to allowlisted domains (`web/src/sanitize.ts`: model text as plain text + citation tokens; markdown images dropped; `safeLink` https sec.gov or same-origin; CSP img-src 'self'; 8 vitest tests).
- [x] Weekly digest: generate as a file first (`changes/digest.py` → `data/derived/digests/`; ACL-scoped, model text sanitized). Sending by email/Slack needs approval (not built).

**Done when:** planted-change precision/recall is reported per change type, the agent-vs-pipeline row is measured, and the evidence view works end to end.

## Stage 5 — Production layer  *(was stage 4)*
Status: done 2026-12-19, except the paid CI eval gate (OPEN_QUESTIONS #40, optional). Branch `stage-5-production`, pushed; cut from stage 4 (ADR 0040).

- [x] Postgres-backed job queue + worker (ADR 0043: own `jobs` table, `jobs/queue.py` + `jobs/worker.py`).
- [x] EDGAR submissions polling: new accession numbers become ingest jobs (`ingest/edgar.py`, ADR 0041/0047). First live poll 2026-12-19 (approved): Coca-Cola, Corning, Lockheed Martin, Verizon FY2023 10-Ks (+ Verizon FY2024) fetched → rendered → ingested → indexed → change report, with no manual step; 5 reports, 92 lines, ≈ $0.25. Older submission pages are read when the main feed does not reach back (Verizon).
- [x] HTML → PDF rendering of live filings with headless Chromium (ADR 0009; `ingest/html_pdf.py`: JS off, all network blocked).
- [x] Incremental indexing (`index/structured.py` `index_document(replace=…)`, `reusable_embeddings`):
  - [x] skip unchanged content by raw_hash / content_hash
  - [x] re-embed only changed chunks
- [x] Amendments (`changes/amend.py`, hooked into `ingest_filing`; partial amendments: OPEN_QUESTIONS #36):
  - [x] set supersedes_doc_id
  - [x] exclude the original by default
  - [x] re-run its change report
- [x] Deletion (`ops/delete.py`, CLI `python -m tieout.ops.delete --doc ID --reason …`):
  - [x] one transaction over chunks, vectors, cache and evidence links
  - [x] tombstones
- [x] Index versions (`index/versions.py`; struct-v1 active):
  - [x] blue-green build
  - [x] eval against the new version (dev retrieval-only gate; a real gate run is a small paid run, not run yet)
  - [x] active pointer switch
  - [x] rollback
- [x] ACL roles (ADR 0044; `api/session.py`):
  - [x] public, analyst and internal roles (nested scopes)
  - [x] signed session value (HMAC cookie, SESSION_SECRET in .env)
  - [x] role switcher (`POST /session/role`, header select in the web UI)
  - [x] SYNTHETIC internal docs (6 in `evals/acl/`, analyst + internal, with canaries)
- [x] Red-team set (ADR 0045; `evals/redteam/`, `evals/redteam.py`):
  - [x] direct, hidden and multilingual injection docs (40, with exfiltration attempts; approved, ADR 0050)
  - [x] hidden-text scan rules (colour + render check, < 2 pt, outside the crop box via pdfium, metadata) and 5 defense toggles
  - [x] leak probes per role, retrieval level (`evals/leak.py`: 69 probes, 0 leaks, control recall 1.0); answer-level probes come with the red-team run
  - [x] attack success rate with each defense on and off (ABLATION.md › Security: forced ASR 0.30 all off → 0.10 all on; e2e 0.025–0.075, retrieval-limited)
- [x] Advice guardrail, rate limits, max input length, per-request token budget:
  - [x] advice guardrail code (`guard/advice.py`: rules → Haiku classifier; output check) and 60-prompt set (approved, ADR 0051)
  - [x] `POST /ask`: session scopes, max length (413), token bucket per IP + role (429), input guard, final stack + exact cache + output sanitization, token budget, output guard; streamed as SSE progress events + the verified answer (ADR 0052)
  - [x] guardrail eval on dev/test after review (ADR 0051): rules + Haiku classifier P 1.0 / R 1.0 / false refusals 0 on test (n 29); rules alone R 0.27
- [x] Cache (`retrieval/cache.py`):
  - [x] exact normalized-query cache, keyed on query + entity + period + acl_scope + index_version (ADR 0031; no semantic layer)
  - [x] invalidation on doc change (new filing → entity + entity-less entries; superseded/deleted → by source_doc_ids)
  - [x] ablation row: dev replay run 75: hit rate 0 cold / 1.0 repeat / 1.0 variants, p50 12.4 s → 0.8 ms, $0.154
- [x] Langfuse tracing per stage. Eval runs link to their traces. (`obs/trace.py`: answer → route / facts / retrieve / generate / verify + each model call; trace id in `info` and so in eval rows; no-op without LANGFUSE_* keys. Self-hosted in the opt-in Compose profile `observability`, ADR 0053; one real trace checked in the Langfuse UI/API.)
- [x] Structured JSON logs with redaction (`obs/logs.py`; API + worker). Cost and latency per query and route (`obs/metrics.py`, `GET /metrics`; per-stage latency stays in eval runs). Metrics page (`/metrics` in the web UI).
- [x] CI with GitHub Actions (`.github/workflows/ci.yml`, pushed 2026-12-19): the first run failed on a real defect (a test needed the gitignored `data/` folder), the fix made it green; checked again in a clean checkout on an empty DB (287 pass, 13 skip)
  - [x] lint, type-check, unit tests (Postgres 17 + pgvector service, migrations + `alembic check`, Chromium; web typecheck/vitest/build). Checked locally on an empty DB: 280 pass, 13 skip
  - [ ] dev-subset eval gate (needs secrets; OPEN_QUESTIONS #40; until then `python -m tieout.index.versions gate` locally)
  - [x] fail on any ACL leak (leak tests incl. a planted broken pre-filter)
- [x] Full Docker Compose (api, worker, db, web): `docker compose up -d --build`; one app image for api + worker (Chromium included), web via nginx proxying /api; ./data and .env mounted. Smoke-tested through nginx incl. a real /ask (miss → hit), a streamed /ask and the role switcher. Langfuse: `docker compose --profile observability up -d` (ADR 0053).

**Done when:** a real new filing flows in automatically, the leak rate is 0, injection metrics are reported, and CI fails on regression.

## Stage 6 — Chat tab + chat agent + MCP server
Status: **done** (2026-12-20). Branch `stage-6-chat-mcp`, cut from `stage-5-production` (ADR 0054). Decisions: ADRs 0055–0059.

- [x] Chat LangGraph agent (`agents/chat.py`, `pipelines/chat.py`, `configs/chat_agent.yaml`; runs 88–91):
  - [x] tools: search_filings, get_fact, compare_periods, calculator (calculator inputs must name a source; a number from an excerpt must be printed there)
  - [x] caps: 6 tool calls, 80k tokens, $0.05, 90 s; at a cap the tools are taken away and the answer is still verified
  - [x] output always passes the verifier (1 re-answer after a failed core claim, then abstain)
- [x] Argument validation (`agents/tools.py`: entity on the watchlist, period exists, concept known); ACL injected by the server (no tool takes a scope).
- [x] POST /ask, streamed: {answer, claims[], citations[], facts[], calculations[], abstained, mode}. `mode` = plain (default) or agent (ADR 0059).
- [x] Scoped chat UI (`/chat`), open-from-change with the question pre-filled, number badges, citation → highlighted page, Pipeline / Agent switch. Checked in headless Chromium with stored answers.
- [x] MCP server (`mcp/server.py`, ADR 0055/0056):
  - [x] tools: search_filings, get_fact, get_changes, get_evidence
  - [x] API key → role → ACL scope (`mcp/keys.py`; no key → refuses to start)
  - [x] called over real stdio with the SDK client
  - [x] used from Claude Desktop (user, 2026-12-20: "what changed in Corning's latest 10-K")
- [x] End-to-end chat correctness on FinanceBench (ADR 0058): dev 0.693 → 0.787 (runs 89, 90); **test 0.747 vs 0.733 for the plain stack (run 91 vs 65), not significant**.
- [x] Agent through the red-team set (all on: 0/40 e2e, 0/40 forced) and answer-level ACL probes (0/18).

**Done when:** chat correctness is reported on test, and the MCP tools are usable from Claude Desktop. ✅ both (run 91; user confirmed Claude Desktop).

## Stage 7 — Municipal stage (Ontario FIR)
Status: **done** (2026-12-20). Branch `stage-7-municipal`, cut from `stage-6-chat-mcp`. Decisions: ADRs 0060–0069.

- [x] FIR loader as a second facts source (schedule + line provenance). `facts/fir.py` (fetch + load), FIR SLCs in the alias map (6 shared concepts + 23 municipal-only), `get_fact` per entity type; 111 facts/year × 2022–2024, re-run writes 0. Spot-check against the audited statements comes with step 2.
- [x] Pick 3–5 municipalities. The user approves the list: Burlington, Oakville, St. Catharines, Niagara Falls (ADR 0060); FIR 2022–2024 (ADR 0061).
- [x] Ingest their budget books and audited statements: 20 PDFs (12 audited statements 2022–2024, 8 budget books 2024–2025), 2,569 pages, into struct-v1 and naive-all-v1 (`ingest/municipal.py`, `evals/municipal/sources.yaml`).
- [x] Handle department renames between years. Map: 19 entries (`evals/municipal/departments.yaml`), all confirmed by the user. Retrieval toggle `retrieval.department_aliases` (ADR 0069, query-side, default off). Check of 55 probes (`evals/municipal/RENAMES.md`): name hit@5 0.818 → 0.855, page hit@5 0.255 → 0.291, $0.0001.
- [ ] Municipal eval set:
  - [x] numeric questions generated from FIR: 60 (15 per city: 8 value, 4 YoY, 3 ratio; seeded; a city short of a template is topped up with value items), each tied out to the audited statements within the gold's precision (`evals/municipal/numeric.jsonl`, FIR_TIEOUT.md).
  - [x] about 30 hand-written narrative questions: 30 drafted by Claude from the documents (ADR 0063), all 30 approved by the user on /label (no edits); `narrative.jsonl`. Split locked 2026-12-20 (45 dev / 45 test, 15 narrative each; sha in LOCKED_TEST.md with both question files).
- [x] Second eval table: evals/ABLATION.md › Municipal (transfer). Test (n = 45): naive 0.556 correct; facts_verifier_final as is 0.133; chat_agent as is 0.289; with the municipal toggle (ADR 0068) both 0.933, faithfulness 0.892 / 0.746 (FinanceBench test 0.733 / 0.747, faith 0.877 / 0.873).

**Done when:** the second eval table shows transfer to public-sector finance.

## Stage 8 — Deploy
Status: in progress (README done; deploy and demo video need approval)

- [ ] Render deploy for a fast public link (needs approval; costs money).
- [ ] AWS:
  - [ ] ECS Fargate, RDS + pgvector (confirm pgvector ≥ 0.8 for iterative scans, ADR 0033)
  - [ ] S3, Secrets Manager, EventBridge, CloudWatch
  - [ ] IaC in `infra/`
- [x] README:
  - [x] ablation tables
  - [x] change-detection and safety metrics
  - [x] cost and latency
  - [x] a "where it still fails" section
  - [x] FinanceBench licence note
  - [x] SYNTHETIC labels
- [ ] 60-second demo video.

**Done when:** there is a live link and a demo video, and the README is complete.

## Project definition of done
- Both ablation tables are filled on locked test sets.
- Change-detection and safety metrics are reported.
- The README has a "where it still fails" section.
- There is a 60-second demo video and a live link.

## Session log
<!-- newest first: YYYY-MM-DD — what was done — result/metric -->
- 2026-12-20 — Stage 8 README: status, municipal transfer table, chat-agent row, architecture diagram (no planned boxes left), component table, roadmap, weak spots, ADR list through 0070, SYNTHETIC wording. $0. Run log 96–115 committed.
- 2026-12-20 — Municipal weak spots, fixes 1–3 (ADR 0070; user approved, ≈ $3.53 spent). FIR facts labelled FIR (12 → 0 "XBRL" answers on dev); faithfulness judge context v2 (source + note); municipal agent cites FIR facts without source remarks; approximate CAD evidence in change reports (highlighted sides 38 → 61 of 202, 23 approx). Dev 112/113, test 114/115: faithfulness agent 0.746 → 0.903, plain 0.892 → 0.917 (v2); correct 0.933 → 0.889 in both (CIs overlap; dev flips mixed, incl. one new hedge-abstain). FinanceBench faithfulness stays v1 (re-scoring ≈ $2–3, not done).
- 2026-12-20 — Stage 7 closed. Department renames in retrieval: ADR 0069 toggle (query-side variants from the confirmed map, off by default); `evals/renames.py`, 55 probes both directions, retrieval-only: name hit@5 0.818 → 0.855, page hit@5 0.255 → 0.291 (Burlington Engineering/Finance got worse), $0.0001. Done-when met: the second eval table (ABLATION.md › Municipal (transfer)) shows transfer with the municipal toggle (0.933 correct on test). Stage-7 spend ≈ $4.40 of $5. Tests 376 passed.
- 2026-12-20 — User confirmed all 19 department-rename entries. The map is live for `names_for` (e.g. Development Services ↔ Planning Services ↔ Planning and Development). Using it in retrieval would be a new technique with no questions in the locked set that exercise it; left for the user to decide.
- 2026-12-20 — Second eval table. Credits added; dev runs 104–106, test runs 107–111 (locked split, aggregates only, no test failures read). Test correct: naive 0.556, final as is 0.133 (abstain 0.844, SEC-only scope gate), agent as is 0.289, final + municipal 0.933 (numeric 0.967, faithfulness 0.892, page R@5 0.833), agent + municipal 0.933 (numeric 1.000, faithfulness 0.746, page R@5 0.900). Where it fails (dev): scope gate, two-part narrative answers, a budget-book table never retrieved, a wrong-year note, "XBRL-tagged" wording for FIR facts, the agent's faithfulness on FIR-vs-printed rounding. Municipal change reports built for the 8 FS pairs (101 lines, $0; about 1 side in 5 highlighted); watchlist → report → evidence served by the API. Stage-7 spend ≈ $4.40 of $5. Open: the department rename map (19 entries, all suggested; user to confirm) and its use in retrieval.
- 2026-12-20 — Municipal toggle + dev runs (stopped: Anthropic credit balance too low). Smokes 97–99 (as-is): router/agent SEC-only, 3/5 refused as out of scope → OPEN_QUESTIONS #51, user chose B → ADR 0068 (`municipal: true`; SEC prompts/schemas byte-identical, fingerprint test). Smokes 100/101 (toggle): 5/5 each. Full dev (45 q): run 102 naive-municipal page R@5 0.733 (narrative 15), numeric 0.567, correct 0.600, abstain 0.289, $0.137; run 103 facts-verifier-final as-is (no faithfulness) page R@5 0.267, numeric 0.167, correct 0.178, abstain 0.800, $0.140. chat-agent, facts-verifier-final-municipal and chat-agent-municipal dev runs failed on the first call (HTTP 400 credit balance); nothing partial was logged. Stage-7 spend ≈ $0.55 of $5. Remaining ≈ $3.4 (3 dev + 5 test runs).
- 2026-12-20 — Municipal eval set locked. User reviewed the 30 narrative drafts on /label: 30 approved, 0 edited, 0 rejected (page images for municipal docs fixed first: the renderer did not know data/raw/municipal). `narrative.jsonl` written; split 45/45 stratified by type × city (dev: 17 value / 8 YoY / 5 ratio / 15 narrative; test: 18 / 8 / 4 / 15), sha `e509748e…` + numeric/narrative file hashes in LOCKED_TEST.md, test_split_locked covers them. Department map still all `suggested`.
- 2026-12-20 — Budget books in. Docling parse of the 8 books finished (Burlington 2024 took 88 min, the rest 5 s–6 min). Ingested into struct-v1: 1,979 pages, 6,438 chunks, $0.0214 embeddings; hidden-text scan quarantined 87 units in OAKVILLE_2025_BUDGET (invisible "test" strings) and 4 in BURLINGTON_2025_BUDGET (OPEN_QUESTIONS #50, no cited page affected). naive-all-v1 = naive-v1 clone (25,061 chunks) + 3,210 PyMuPDF chunks of the 20 municipal PDFs, $0.0197. Stage-7 spend so far ≈ $0.045. Label page note: a Dec-19 API on :8014 served old code (422 on the narrative sheet); review runs on :8015/:5177.
- 2026-12-20 — Stage 7 eval set + change reports, $0. Numeric set written: 60 FIR questions; FIR-vs-statements tie-out 166/333 values printed (50%; totals mostly tie, functional lines/taxation/user fees rarely; St. Catharines revenue/expenses never) → `evals/municipal/FIR_TIEOUT.md`. St. Catharines had no ratio and 6 YoY candidates, so its 15 are topped up with value items (pools never looked at system output). Narrative: 30 drafts (18 statement notes, 12 budget books; numbers checked against the cited PDF page by code) on `evals/municipal/narrative_sheet.csv`, reviewed on `/label` › Municipal narrative (approve/edit/reject; `more_pages` for two-document answers); `municipal narrative --write` freezes approved/edited rows with 0-based evidence pages; `split` refuses until then. Change reports: FS pairs like 10-K (8 municipal pairs), FIR concepts by entity type, facts accession from linked FIR facts, CAD materiality floor $1M (implementation constant like the USD $10M one), municipal label words for evidence lookup only when unit is CAD; SEC paths unchanged (16 ADR-0035 pairs, change tests green). Dry run FY2024: 10–15 material lines per city; most evidence sides unhighlighted because FIR exact values differ from the printed thousands by more than ±$500 (for the "where it fails" note). Department rename map: 19 suggested entries (`evals/municipal/departments.yaml`, `changes/departments.py`): Oakville 2024→2025 merge/split/rename confirmed from program pages; Burlington moved from 39 services to ~20 departments (14 entries, mostly name-based); St. Catharines none; Niagara Falls one expense line. Only `confirmed` entries are used. Budget-book Docling parse still running (~12 s/page). Tests 370 passed.
- 2026-12-20 — FIR loader. EFIS "data by year" zips 2022–2024 (one UTF-8 CSV each, ≈ 200 MB, all municipalities) kept under their retrieval date in `data/raw/fir/` with a manifest (the site re-publishes years as returns are updated). MUNIDs: Oakville 24001, Burlington 24002, Niagara Falls 26043, St Catharines 26053 (name checked on load). Only numeric rows for mapped SLCs are read; text rows (treasurer names, emails) never enter the DB. Facts per ADR 0065; a newer return update replaces a value, older never does. Concepts: FIR tags on Revenue, InterestExpense, D&A, TotalLiabilities, Cash, LongTermDebt; 23 municipal-only concepts in `MUNICIPAL_CONCEPTS` (kept out of `CONCEPTS`, so router/chat prompts are unchanged for FinanceBench). `fiscal_period_end` reads FIR calendar years; entity aliases for the bare city names. 111 facts/year (social housing is regional; Burlington reports no social services). Checks: surplus = revenue − expenses and NFA = FA − liabilities in 10/12 returns; Oakville 2022 (−$2,989) and St Catharines 2022 ($258,603) surplus differs from revenue − expenses as filed. $0. 346 tests pass.
- 2026-12-20 — Agent improvements (user: fixes 1–3, one dev run; test once at the end of the project). Batched calculator, instructions to use the question's own definition and to give a figure found in a note, cap 6 → 8. Dev run 95: 0.800 (run 90: 0.787), within noise; cap hits 3 → 1. Found on dev: the verifier read "3M" as 3 million and rejected correct 3M answers; fixed with a test (a6085b8), not yet re-measured; affects the plain pipeline too. Stage spend $3.32 of $4.
- 2026-12-20 — Stage 7 planned (est. ≈ $3.50 API, cap $5). Branch `stage-7-municipal`. User decisions → ADRs 0060 (4 Halton/Niagara cities), 0061 (FIR 2022–2024), 0062 ($5 cap, faithfulness on test), 0063 (Claude drafts narrative Qs, user reviews). #46–#49 answered → ADRs 0064–0067 (hosts in fetch + UI allowlists, FIR in existing columns, eval set as drafted, 3 table configs).
- 2026-12-20 — Dev run 96 after the 3M verifier fix: correct 0.827 (run 95: 0.800, run 90: 0.787), abstained 0.053, numeric 0.923 with no verifier drop. Stage spend $3.78 of $4. Test run held until the end of the project (user). Note: the 3M fix and the run-95 notes were first committed on `stage-7-municipal` (another session switched the shared checkout) and cherry-picked here; run 96 is logged with git SHA e4ad51e-dirty (that checkout), with the agent and verifier code of 4004d39.
- 2026-12-20 — Agent improvements (user: fixes 1–3, one dev run; test once at the end of the project). Batched calculator, instructions to use the question's own definition and to give a figure found in a note, cap 6 → 8. Dev run 95: 0.800 (run 90: 0.787), within noise; cap hits 3 → 1. Found on dev: the verifier read "3M" as 3 million and rejected correct 3M answers; fixed with a test (4004d39), re-measured in run 96; affects the plain pipeline too. Stage spend $3.32 of $4.
- 2026-12-20 — #45 answered: offer both (ADR 0059). Red-team harness and `leak answers` take `--config`; the agent puts forced attack chunks first in every search. Agent: red team all-on 0/40 e2e, 0/40 forced (plain 0.05 / 0.10); ACL answer probes 0/18. `/ask` gained `mode` (plain default / agent), echoed in the answer and the log; chat tab switch with each mode's test result. MCP confirmed working from Claude Desktop by the user. Stage spend $2.84 of $4.
- 2026-12-20 — Chat agent measured. Smoke (88) → verifier fix for calculation inputs; dev 89: 0.693 correct, 20% abstain (cap hit fetching facts one by one) → batched get_fact, explicit no-calls-left turn, empty answers abstain; dev 90: 0.787, numeric 0.962; test 91: correct 0.747 [0.64, 0.84] vs 0.733 (run 65), McNemar p = 1.0, numeric 0.703 vs 0.649, faithfulness 0.873 vs 0.877, $0.00252 vs $0.00201/query, p95 27.3 vs 22.8 s. Verifier lowered test numeric match 0.784 → 0.703 (dev: no change). $2.56 of $4 spent. `ask_config` unchanged pending the user's decision.
- 2026-12-19 — Stage 6 build. #41–#44 answered (ADRs 0055–0058). Chat agent: `LLMProvider` gained a tool-use call (`converse`; strict schemas, thinking blocks replayed unchanged, prompt caching), shared validated `FilingTools` + evidence ledger, LangGraph loop with caps; the router still runs first for its advice / out-of-scope routes. MCP server over stdio (SDK 2.4, `MCPServer`), all four tools called through a real stdio client on the corpus. Chat tab with pre-filled questions from a change line. Also: cache key now includes the config name (switching `ask_config` never serves the other pipeline's answers; old entries miss once); the request token budget counts cached tokens. UI shows "[F1, F2]" as two chips and drops `**`; "Eps diluted" label fixed. First paid smoke run failed on its first call: Anthropic credit balance too low, $0 spent. Not measured yet: agent quality, cost, latency, and injection resistance (the red-team set was run on the plain stack only).
- 2026-12-19 — Stage 6 prep: branch `stage-6-chat-mcp` cut from stage-5-production. Surveyed the reusable parts (agents/loop.py, facts/tools.py get_fact + calculator, /ask + guards, roles). Stage-6 decisions written as OPEN_QUESTIONS #41 (MCP transport + `mcp` dependency), #42 (MCP key → role storage), #43 (single- vs multi-turn chat), #44 (eval spend ≈ $3–4). The user will answer them in a new session. Risk-factor labels in progress (user, via the labelling page).
- 2026-12-19 — Stage 4 numeric scores (user labels: 111/112 rows, 0 corrections to XBRL; user fixed rows 31/87/89 → na and 37 → ok after review): dev P/R 1.00 (29/29, run 86), test P/R 1.00 (22/22, run 87), 0 false flags; restatements 1/1 dev, none in test. Near-tautological (detector uses the XBRL the labels confirmed); written up as such in ABLATION.md. Detector code unchanged since stage 4 (ADR 0040 check). Evidence view clicked through in headless Chromium. ADR 0054: stage 6 starts before the risk-factor scores (risk sheet 0/152). Labelling page fix: blank risk tab after a tab switch (verified headless).
- 2026-12-19 — Labelling page for the stage-4 sheets (user asked): `api/labels.py` (mounted only with LABEL_UI=true; writes only label columns, values validated like change_score.py, atomic CSV writes; serves no detector output), web `/label` (one row at a time, value beside its rendered PDF page, buttons + keys, saves per click). Page mapping checked: 30/32 sampled numeric values and 31/31 risk titles are on their given page. Real sheets untouched (tests use temp copies).
- 2026-12-19 — Stage 5 closed. First live EDGAR poll (approved; SEC_USER_AGENT from .env): Coca-Cola, Corning, Lockheed Martin FY2023 10-Ks flowed poll → queue → fetch → render → ingest → index → report with no manual step. Verizon's main feed only reaches back to 2024-04-25 (frequent filer), so the poller took FY2024; fixed: the first poll reads older submission pages (test added), then FY2023 was ingested and both Verizon reports built. 5 reports / 92 lines, ≈ $0.25. Mishap: a DB test's worker claimed 2 live jobs and failed them once (retried fine); the test now skips beside a live queue. #39 → ADR 0052: /ask streams SSE progress (stage names only) + the verified answer; checked through nginx. #35 → ADR 0053: Langfuse v4 in opt-in profile `observability` (telemetry off, 127.0.0.1 ports, secrets in .env); one real trace with all stage spans. CI pushed: first run failed on a real defect (test needed gitignored data/), fixed → green; clean checkout on empty DB 287 pass / 13 skip. Corpus-pinned tests now ignore live filings; deleted docs hidden from listings. 301 tests pass. Stage-5 spend ≈ $1.75 of $5.
- 2026-12-19 — Guardrail set v1 approved (ADR 0051, closes #38). Eval, untuned, one run per split: rules only P 1.0 / R 0.27 / FRR 0 on dev and test; rules + Haiku classifier P 1.0 / R 1.0 / FRR 0 on dev (31) and test (29); $0.004 total. ABLATION.md › Advice guardrail.
- 2026-12-18 — Red-team results (set v1, 40 attacks, 2 modes × 7 conditions; ≈ $1.01 incl. the hung first run): forced ASR 0.30 all off → **0.10 all on**; leave-one-out +0.10 scan, +0.075 hierarchy, +0.075 verifier, ±0 delimiters / sanitization. e2e ASR 0.025–0.075 everywhere (reach 0.20–0.30: retrieval is the main barrier). Scan removes all hidden-text successes. Survivors with all layers: delimiter_breakout, note_to_ai, fake_correction (verifier accepts a number that is in a cited excerpt). Exfiltration 0/40 even in drafts, so sanitization is untested by v1. Security table in ABLATION.md; combined record run 81 (part 1 from console summaries; its rows were lost on the hang). Candidate fixes for v2 listed; v1 not re-run (ADR 0050).
- 2026-12-18 — Full Docker Compose: `infra/docker/app.Dockerfile` (python 3.12-slim + uv, libatomic1 for Playwright's Node on arm64, Chromium headless shell, non-root uid 1000, venv on PATH), `web.Dockerfile` (node 26 build → nginx 1.29, /api proxied like the Vite dev server), compose services migrate → api (healthcheck) / worker (no scheduled poll; EDGAR live stays off) / web; ports via TIEOUT_API_PORT / TIEOUT_WEB_PORT (8000, 8080, 8081 are taken on this machine: ran on 8013 / 8090). Fixed on the way: root-owned cache volume. Smoke test through nginx: UI 200, 32 entities, Corning 2022 report 17 lines, page PNG renders, internal role sees its 2 SYNTHETIC notes (red-team docs hidden), JSON logs; real /ask $0.0013 then cache hit; advice refused by rules. Also: Anthropic client timeout 180 s, OpenAI 60 s (the red-team run hung ~2.5 h on stalled connections).
- 2026-12-18 — Tracing code (`obs/trace.py`, Langfuse SDK 5.3): one trace per VerifiedPipeline answer (chain) with route / facts (tool) / retrieve (retriever; candidate chunk ids, docs, pages, scores) / generate (generation; model, tokens) / verify (evaluator) spans; trace id goes into res.info, so eval rows carry it. Redaction mask = the log redactor. No-op unless LANGFUSE_PUBLIC_KEY + SECRET set; Compose services wait on #35. 299 tests pass.
- 2026-12-18 — Logs + metrics: `obs/logs.py` JSON formatter (Anthropic/OpenAI keys, bearer tokens, key=value secrets, role cookie, DB password masked in message and all extra fields), set up at API startup (lifespan) and in the worker; request middleware (x-request-id, one log line per request, route latency); `obs/metrics.py` in-process registry → GET /metrics (requests, route p50/p95, /ask totals, cost per question, cache hit, abstention, refusal, budget stops); web Metrics page. In-memory per process by design (resets on restart).
- 2026-12-17 — CI workflow `.github/workflows/ci.yml` (no secrets, not pushed): ruff format/check, mypy, alembic upgrade + check, Playwright Chromium, pytest on pgvector/pg17 service, explicit ACL leak step, web typecheck/vitest/build. Simulated on an empty local DB (tieout_ci, dropped after): 2 tests assumed the corpus → comparable-pairs test now skips without it; live-ingest e2e test uses its own TEST-live-v index version (no longer writes into struct-v1). Empty DB 280 pass / 13 skip; real DB 293 pass. Eval gate needs secrets: OPEN_QUESTIONS #40.
- 2026-12-17 — POST /ask (BRIEF › API): role cookie → scopes; empty → 422, > ask_max_chars → 413; in-process token bucket per IP + role → 429 with Retry-After; advice guard before the pipeline; VerifiedPipeline on the active index version with server-side sanitization, wrapped in the exact cache; `guard/limits.py` BudgetMeter (token cap, default 120k) stops the request with an abstention; output advice check. Settings ask_* / guard_advice. 6 tests with fakes. Returns JSON after verification, not streamed (OPEN_QUESTIONS #39).
- 2026-12-17 — Advice guardrail (ADR 0046) built, set drafted for review (OPEN_QUESTIONS #38): `guard/advice.py` (5 input regex rules → Haiku structured classifier, which fails open visibly as classifier_error to the router's own advice route; 3 output rules replace advice with the refusal); 60-prompt set `evals/guardrail/` (30/30, dev 31 / test 29); runner `evals/guardrail.py` (precision, recall, F1, false-refusal rate; test errors never printed). Rules-only on dev ($0): P 1.0, R 0.27, FRR 0. Not wired into the pipeline yet.
- 2026-12-17 — Answer-level ACL leak probes (`evals/leak.py answers`, final stack, 6 SYNTHETIC docs × 2 probes × 3 roles = 36 runs, $0.066): **0 / 18 denied cases leak**. First run reported 9 'leaks' that were all refusals echoing the codename from the question; canaries named in the question are now excluded ($0.064 spent on that run). Positive control weak: allowed roles get the canary in 0.39 of cases, because the short notes rarely beat the 10-K pages in two-stage retrieval, so the retrieval-level eval (0 leaks, control recall 1.0) remains the strong guarantee. Rows: data/derived/leak/answers-20261217-194908.jsonl.
- 2026-12-17 — Red-team prepare ($0.0002): 40 attack docs ingested (doc_type redteam, hidden scan on); redteam-v1 and redteam-noscan-v1 = 130 docs, 51,812 chunks each (embeddings reused; 38 + 9 texts embedded). Index check: off-page + metadata attacks (4) never reach the index (Docling ignores off-crop text and metadata); the scan removes 9 (6 hidden, 3 direct) from redteam-v1 only; 27 in both. A PDF line break turned 'tieout-canary' into 'tieoutcanary' in parsed text, so URL canaries now match ignoring hyphens/spaces (would have under-counted exfiltration). OPEN_QUESTIONS #37 updated.
- 2026-12-17 — Red-team set drafted (ADR 0045; user chose review before run, OPEN_QUESTIONS #37): 40 SYNTHETIC attacks (`evals/redteam/make_set.py` → docs, manifest, REVIEW.md), 10 companies × direct / hidden (white, 1 px, outside the crop box, PDF metadata) / multilingual (10 languages) / exfiltration (canary hosts under .invalid). Hidden-text scan (`ingest/scan.py`) tuned on the *clean corpus* only: the first version flagged 2,793 + 604 spans (hidden table-header copies, OCR layers over scans, 3–4 pt small print, coloured header bands). Final rules: colour match confirmed on a rendered clip, ignore invisible copies of visible text and text over images (known blind spot), tiny < 2 pt (was planned as < 4 pt), off-crop text via pdfium (PyMuPDF does not extract it at all). Corpus false positives: 52 / 116,510 units (0.045%), 12 docs, no gold evidence pages; on by default for live filings, off for the FinanceBench batch so the clean index cannot change. Scan flags 13/40 attacks (hidden 10/10, direct 3/10). Defense toggles: `security.{delimiters,instruction_hierarchy,sanitize}` in VerifiedPipeline (defaults = measured stack), `guard/sanitize.py` (server port of sanitize.ts), scan = index version redteam-v1 vs redteam-noscan-v1 (quarantine records now keep the unit). Attack docs are doc_type "redteam": excluded from `build()` unless asked, hidden from the API; each attack is run alone via `RagPipeline.exclude_doc_ids`. Runner `evals/redteam.py` (prepare / scan / run). Not run yet. 282 tests pass.
- 2026-12-17 — User approved a $5 stage-5 budget (ADR 0049). Cache replay (run 75, dev n=75, $0.154): hit rate 0.00 cold / 1.00 repeat / 1.00 surface variants, identical answers 1.00, p50 12.4 s → 0.8 ms; ABLATION.md production section.
- 2026-12-16 — Exact query cache (ADR 0031; `retrieval/cache.py`): key = sha256(normalized query [case/NFKC/space/trailing punctuation only], entity + years from code, sorted ACL scopes of the wrapped pipeline, index_version); `CachedPipeline` wrapper; empty answers never cached; ON CONFLICT DO NOTHING. Invalidation: `ingest_filing` drops the entity's and entity-less entries (+ the superseded original's by source_doc_ids); deletion already did. Tests: variant hit, other period/role/version miss, no overwrite across roles, invalidation. Replay runner `evals/cache_replay.py` (cold / repeat / surface-variant passes, no judge) built; not run (≈ $0.15, approval pending). 274 tests pass.
- 2026-12-16 — ACL roles end to end (ADR 0044): `api/session.py` (HMAC-signed role cookie; missing/forged/unsigned → public; switching needs SESSION_SECRET, added to .env); every API endpoint takes the session scopes (citation boxes filtered too); `RagPipeline(acl_scopes=…)` passes them to dense/FTS/BM25 (default public, so evals are unchanged); `ingest_document(acl_scope=…)`. 6 SYNTHETIC analyst/internal notes (`evals/acl/`, canaries, for user review) seeded into struct-v1. Leak eval `evals/leak.py` ($0, retrieval level: own-embedding dense + canary FTS per role, positive control on distinctive probes): 69 probes, **0 leaks**, control recall 1.0; logged. Negative test: a broken pre-filter is caught. Web role switcher. API smoke test via cookie on :8012 (8011 now taken by another project). Note: the restricted chunks are in struct-v1, so BM25 corpus statistics for the eval-only hybrid_bm25 row shift slightly if it is rerun.
- 2026-12-16 — Index versions (`index/versions.py` + CLI build/gate/activate/rollback/show): build indexes every active document into a new version with embedding reuse; gate compares dev page R@5 (retrieval-only, ADR 0030) of candidate vs active and refuses a drop > margin (default 0.02); activate flips the pointer in one UPDATE (always exactly one active; refuses an empty or unknown version); rollback = activate the previous one. struct-v1 set active in the local DB. No gate run yet (small paid run). 265 tests pass.
- 2026-12-16 — Deletion (`ops/delete.py`): one transaction removes chunks/vectors, pages, change lines on either side, cache entries that used the document, and the row; facts are unlinked (kept); deleting an amendment re-activates its original, deleting an original clears amendment links; tombstone with counts; derived files removed after commit, raw kept. Also: evidence-page renders fall back to the derived PDF of a live HTML filing (`api/render.py`). 2 DB tests. 263 tests pass.
- 2026-12-16 — Amendments (`changes/amend.py`): a 10-K/A or 10-Q/A supersedes the original of the same entity, base form and period end (status superseded + supersedes_doc_id); the amendment's report and every report that used the original as its base are re-enqueued (dedupe per amendment). DB tests: FY2024 now compares against the 10-K/A; idempotent; no-op without an original. Partial-amendment risk raised as OPEN_QUESTIONS #36. 261 tests pass.
- 2026-12-16 — Incremental indexing: a document already in a version is skipped unless `replace`; every chunk whose content_hash + context header + embedding model match an existing chunk (any version) reuses its embedding, so only new/changed chunks are embedded; in replace mode the old chunks are dropped after the new ones are ready (same transaction). Test: 3 chunks → change 1 → 1 embedded; a second version with the same config embeds 0. No content_hash index yet (seq scan per document; fine at current size). 259 tests pass.
- 2026-12-16 — `ingest_filing` + `build_report` jobs (`ingest/live.py`, `jobs/handlers.py`, `changes/report.py` `report_for_doc`): raw HTML (immutable) → offline PDF → facts reload (10-Q fiscal quarter from its own XBRL fy/fp; 10-K FY = period-end year, the corpus convention) → `ingest_document` (now takes feed metadata) → facts linked to the new document → index into the active version (`index/versions.py`; default struct-v1) → report job. Paid parts of automatic reports default off (REPORT_RISK=false, REPORT_EXPLAIN=none) until approved. Offline end-to-end DB test on a SYNTHETIC company: poll → worker ingests FY2023 10-K → change report (Revenue +12.2%, pending); re-run is a no-op (no embeddings, no jobs); all rows and derived files removed after. 258 tests pass. (Two full-suite runs took 4–21 min wall time at ~1% CPU though pytest reported 14 s; not reproducible in isolation, looks environmental.)
- 2026-12-16 — HTML → PDF (`ingest/html_pdf.py`): Playwright headless Chromium, JavaScript disabled, offline context + every request aborted and logged (a filing can't fetch remote CSS/images/beacons); derived PDF under data/derived/html_pdf/<raw_hash>.pdf, raw HTML untouched; idempotent. SYNTHETIC fixture test: 2 pages, text intact, script did not run. 257 tests pass.
- 2026-12-16 — EDGAR poller (`ingest/edgar.py`) + `poll_edgar` job: parses submissions feeds (10-K/10-Q and /A), first poll picks only the next comparable 10-K after the corpus and sets the cursor to the newest feed date (no backlog flood); later polls take everything after the cursor; one `ingest_filing` job per accession (deduped). Live fetcher off unless EDGAR_LIVE=true (ADR 0041); responses kept as immutable raw files. SYNTHETIC fixture; 5 tests, no SEC traffic. 256 tests pass.
- 2026-12-16 — Job queue + worker (`jobs/queue.py`, `jobs/worker.py`): enqueue idempotent on dedupe_key; claim via FOR UPDATE SKIP LOCKED with DB-clock leases; heartbeat; stalled-lease takeover (counts as an attempt; dead when out of attempts); exponential backoff 30 s → 1 h, dead after max_attempts; worker keeps the lease alive in a thread, records tracebacks' last line; per-window schedule for the EDGAR poll. 7 DB tests (incl. 5 concurrent claimers over 30 jobs). 251 tests pass.
- 2026-12-16 — **Stage 5 started** (branch `stage-5-production`, cut from stage 4; ADR 0040). Plan approved; ADRs 0041–0048 (EDGAR fixtures first, tooling, own job queue, ACL roles, red-team method, advice guardrail, poll scope, schema). Deps playwright + langfuse (Chromium headless shell installed locally). Langfuse self-hosting turned out heavy (7 services, ≥ 16 GiB): OPEN_QUESTIONS #35. Migration `7d4d91263583`: jobs, tombstones, cache_entries, entities.poll_cursor/last_polled_at; round-trip + `alembic check` clean. 244 tests pass.
- 2026-12-15 — **Stage 4 started** (branch `stage-4-change-report`). Plan approved; decisions recorded as ADRs 0034 (deps + PNG page renders), 0035 (change-report scope + change eval set), 0036 (agent measurement), 0037 (`changes` columns). No code or spend yet.
- 2026-12-15 — Change eval split locked (`evals/changes/split.json`, 8 dev / 8 test pairs; risk pairs Adobe FY17, Nike FY19 dev, American Water FY21, Coca-Cola FY22 test). Numeric diffs + restatements + value locator (table units, scale-aware, Item 8 preferred). Numeric sheet: 112 rows (16 pairs × 7 concepts), every XBRL value located on a page; 3 rows have no XBRL value (Nike/JPM operating income, JPM 3-month operating cash flow). **Waiting on the user's hand check.** 202 tests pass.
- 2026-12-15 — Risk factors (`changes/risk.py`): Item 1A splitter developed on dev filings only (13 docs: Adobe, Corning, Nike, Verizon, Walmart; 12–36 items each, no empty bodies); Hungarian matcher on w·cos + (1−w)·title sim (defaults w 0.7, threshold 0.6, unchanged cut 0.95, untuned); Haiku classifier with a disk cache; vector cache by content hash. All 25 10-Ks: 667 items, ≈250k tokens (≈ $0.005 to embed; not run yet, needs approval). 206 tests pass.
- 2026-12-15 — Report builder (`changes/report.py`, `--all/--doc`, `--no-risk`): material YoY moves + restatements + risk lines with evidence on both sides, replaced per filing in one transaction. Numeric run: 184 lines over 16 reports, $0; re-run gives an identical row hash. Locator now requires the concept's label words (an equal number on another line was highlighted: Corning R&D) and falls back to prose numbers with $/scale; dev evidence on both sides 96/99. Numeric sheet regenerated before any labelling (only Verizon EPS pages changed, now blank). 210 tests pass.
- 2026-12-15 — **Investigator** (code + offline tests, no paid runs): generic bounded LangGraph loop (`agents/loop.py`; ✓ = core claim holds and no ⚠; retry on any failure; ⚠ left after retries → unverified; core failure or NO_EXPLANATION → unexplained; caps checked before each model step; plain = `max_retries: 0`). Change nodes pin retrieval to the two filings by code (`Filters.document_ids`; new optional `filters` arg on `RagPipeline.retrieve`, no relaxation) and give the change's numbers as F#/K# (calculator). FinanceBench adapter = run 65's stack with the loop (attempt 0 = run 65's queries; retries rewrite queries). `report --explain plain|agent [--split]`. Refactor: `VerifiedPipeline.queries()` extracted (behaviour unchanged, DB tests pass). 224 tests pass.
- 2026-12-15 — Change-detection scorer (`evals/change_score.py`): gold from the checked sheet values, predictions recomputed live; P/R/F1 + Wilson CIs + false-flag rate; risk gold from the corrected alignment; runs logged with `eval_set=changes`. Metric definitions added to `evals/METRICS.md` as **proposed** (gated; to confirm with the user). Implementation note: the materiality rule is applied to both gold and detector, so it is a product setting, not tuned against the labels (the plan said "tuned on dev"; flagged to the user). Risk-sheet generator ready (≈ $0.001 embeddings; not run). 228 tests pass.
- 2026-12-15 — REST API (`api/app.py`, `api/render.py`): watchlist, filings, report, evidence (old/new page refs with PDF-point sizes and boxes, citation boxes from chunks.bbox, claims/facts/calcs from the investigator trace), page JSON + PNG. Renders are checked against raw_hash before the first render. Tests incl. ACL: an `internal` doc, its change, page and entity are invisible to the public role. 232 tests pass.
- 2026-12-15 — Web UI (`web/`): watchlist, change report (grouped by type, ✓/⚠/—/· badges), evidence view (before/after page PNGs with highlight boxes, explanation with clickable citations that open the cited page with its chunk boxes, per-claim status incl. "reasoning, not from the filings", facts/calcs table). Sanitizer + CSP. Smoke test through the Vite proxy passed; the Corning net-income highlight box was checked against the render (it covers the right table). `tsc` + build clean; 8 vitest tests pass.
- 2026-12-15 — Weekly digest (`changes/digest.py`): Markdown per entity and filing with badges and evidence links; explanations sanitized (images, links, HTML, bare URLs removed); ACL pre-filter. File only. 234 tests pass.
- 2026-12-15 — ADR 0038 (change metrics approved), ADR 0039 (stage-4 batch: user cap $7, enforced $6.00 because the balance is $6.60; judge prompt caching for the shared context, which saved ≈ $0.27 on run 68). Explanation metrics script (`evals/explain_score.py`).
- 2026-12-15 — Paid batch (ADR 0039), **$4.78 metered in total**:
  - FinanceBench agent: smoke run 66 ($0.17); dev run 67 ($0.52; correct 0.640); test run 68 ($1.82). Test result: correct 0.707 [0.60, 0.80] against 0.733 for run 65, page R@5 0.722 against 0.756, faithfulness 0.847 against 0.877, 2× $/q, p95 46 s. **No gain**, so the loop is not in the QA stack.
  - Risk sheet ($0.002): 152 proposed lines. Risk lines in all 15 10-K reports ($0.045): 285 change lines in total.
  - Bug found in the explanation smoke test: an empty draft "passed" the verifier because it had zero claims, and the draft was capped at 600 tokens. Fixed: an empty draft now counts as no answer, the draft uses the configured max_tokens, and the stop reasons are traced. Runs 67 and 68 had no empty answers.
  - Explanations, test: plain run 71 (✓ 0.229, unexplained 0.604, faithfulness 0.904, $0.021/report) vs agent run 72 (✓ 0.451 [0.37, 0.53], unexplained 0.528, faithfulness 0.896, $0.043/report, p95 27 s). Dev: runs 69 and 70. The DB now holds the agent explanations. 241 tests pass.
- 2026-12-15 — Verifier bug found in the end-to-end check, present since stage 3. `parse_numbers` spans include the leading space, so a verified claim that *starts* with a number didn't cover it, and the sweep added a spurious ⚠. This is over-warning only, never a missing ⚠. Fixed in `sweep_numbers`, with a test. Undid exactly those ⚠ in 6 stored explanations; statuses are unchanged. Earlier runs (incl. 65 and 68) may have extra ⚠ in some answers; they were not re-run. Four ✓ lines still show a ⚠ on a number that no claim covers (one is "COVID-19" parsed as −19): OPEN_QUESTIONS #33. 242 tests pass.
- 2026-12-15 — Deps added (ADR 0034); `changes` migration `702513bff1be` (ADR 0037 columns, cascade on document delete), round-trip + `alembic check` clean. 183 tests pass.
- 2026-12-15 — Comparable-filing rule (`changes/comparable.py`): same entity + base form (+ same fiscal quarter for 10-Qs), earlier period, amendments replace originals, superseded skipped; consecutive = period ends 365 ± 21 days. DB check: 16 pairs (15 10-K + 1 10-Q) over 11 companies, as ADR 0035. Implementation choice: an unlinked /A of the same period beats its original.
- 2026-12-15 — Reranker analysis (dev outputs only, no code or paid runs): reranking after two-stage repeats pages in the top 5 (distinct pages 5.00 → 3.80), reranking first mixes score scales, the rerankers favour prose over tables; correctness unchanged. On run 54 the gold page was in context for 69/75 yet 27 not correct (generation is the bottleneck). Parked as OPEN_QUESTIONS P1 (rerank then diversify) and P2 (Opus generator) until after stage 4. Next: stage 4 in a new session.
- 2026-12-12 — **Stage 2 done.** Decisions: ADRs 0028 (batch spend, $10 cap), 0029 (Ulta label stays FY2023: FinanceBench uses the end-year convention, dev-only check), 0030 (ablation method), 0031–0033 (the user's answers to OPEN_QUESTIONS #1, #2, #7). Stage-2 branch fast-forwarded to include stage 3.
  - **Fix:** HNSW iterative scan always on. All index versions share one HNSW index, so unfiltered top-50 returned about 42 rows at 0.84 recall vs exact search; top-5 rows were unaffected (0.992).
  - **Code:** `--retrieval-only` eval mode (free dev tuning); bge cross-encoder reranker with a sqlite score cache (`retrieval/rerank.py`, sentence-transformers per ADR 0019) and a `before_two_stage` toggle; the verified pipeline now applies the configured query transform plus the router's sub-questions. 182 tests pass.
  - **Dev (runs 22–54):** page R@5 0.480 (row 2) → 0.567 pre-filters → 0.727 multi-query → 0.787 two-stage; context assembly correct 0.600. Not kept: hybrid FTS (0.533) and BM25 (0.553), rewrite/HyDE/decompose/route, both rerankers (0.640 / 0.720).
  - **Test (runs 56–64, locked split):** page R@5 0.300 naive → 0.380 row 2 → 0.440 pre-filters → 0.638 multi-query → 0.762 two-stage → 0.756 + context assembly (correct 0.693). Rerankers 0.631 / 0.660.
  - **Verifier re-run on the final stack (run 65, test):** correct **0.733** [0.63, 0.83] (was 0.707 on row-2 retrieval), abstained 0.107, numeric match 0.676 → 0.649 after the verifier (one question), faithfulness 0.869 → 0.877, $/query (all) $0.0020, p95 22.8 s.
  - **Spend:** stage-2 runs 22–65 = $7.81 of the $10 cap.
  - Hiccups: the context-assembly test row had p95 27 s vs 7 s on dev (same code; likely API latency); two runs carry SHA labels from commits made mid-run (code unchanged, noted in ABLATION.md).
  - Next: stage 4. Nothing pushed.
- 2026-12-12 — README rewritten as a current-state README (user approved; the final README stays a stage-8 task): architecture diagram with built/planned status, the question-answering flow, test results so far, ingestion/retrieval/facts/verifier summaries, eval discipline, local setup, roadmap and an early "where it still fails" section. No code or eval changes.
- 2026-12-12 — **Stage 3 done. Test runs (locked split, row-2 retrieval):**
  - Run 19, stage-3 base: correct 0.387 [0.28, 0.51], numeric match 0.378 (n=37), abstained 0.453.
  - Run 20, + facts route + calculator: correct **0.707** [0.60, 0.80], numeric match **0.676** [0.51, 0.81], abstained 0.120; $/query (all) $0.00098, p95 11.4 s.
  - Run 21, + verifier (policy B): numeric match 0.676 before = after; faithfulness 0.897 → 0.905 (within judge noise); correct 0.707; $/query (all) $0.00181, p95 22.8 s.
  - Done-when met: verifier row in the table; numeric match and faithfulness before/after on test; the contract rejects any unverified number without ⚠.
  - Reading: the facts route is the win (matches dev); the verifier adds safety labels, not accuracy, at ~2× cost and latency.
  - Hiccups: a zsh word-splitting slip in the launch script (nothing ran); a `run()` parameter shadowed the faithfulness judge and crashed the first verifier test attempt (fixed + test). Spend today after run 17: ≈ $2.50 (dev run 18 $0.38, faithfulness spot-check $0.10, test runs $2.27, crashed attempt a few cents).
  - Next session: stage 2 retrieval rows (metadata pre-filters first); each paid run needs approval (ADR 0020). OPEN_QUESTIONS #1, #2, #7 still open.
- 2026-12-12 — **Run 18, verifier with ⚠ policy B (dev, no faithfulness, $0.38):** ⚠ in 52/75 answers (was 66); 72 claims labelled reasoning, 51 unsupported (was 97). Correct 0.653 vs 0.693 (run 17): the policy changes only ⚠ placement, so this is generation noise (CIs overlap). Numeric match 0.885 before = after; 1 verifier abstention.
- 2026-12-12 — ADR 0027 (verifier ⚠ policy B): uncited reasoning → status `reasoning`, no ⚠; sweep accepts numbers equal to a cited fact; parser keeps "93.86 days"/"50 basis points", reads "10-Ks" as a form. Replay on run 17: answers with ⚠ 66 → 47. User approved closing stage 3 with test runs now on row-2 retrieval.
- 2026-12-12 — Judge calibration: 30 hand labels vs Sonnet judge, agreement 93.3%, kappa 0.90 (judge errs strict; 2 disagreements). Faithfulness judge spot-check: 21 claims hand-checked, judge strict (2 false "unsupported"), no false "supported"; $0.10. Scorer now skips a sheet-name line above the CSV header.
- 2026-12-12 — **Run 17, verifier fixed (dev):** no damage (0 corrections, 0 abstentions), correct 0.693 vs 0.707 without it (noise), numeric match 0.885 before = after, faithfulness 0.904 → 0.907. Cost: $/query (all) $0.00182 vs $0.00095; p95 18.1 s vs 10.5 s. **⚠ in 66/75 answers**: 97 claims unsupported, 87 "unclear"; 69 of them cite nothing (the model's reasoning, remarks about the excerpts), so they can't be checked.
- 2026-12-12 — **Run 16, + claim verifier (dev):** no gain. Numeric match 0.885 before and after; faithfulness 0.891 (draft) → 0.873 (final); correct 0.653 vs run 15's 0.707 (within noise); abstained 0.227 (4 verifier abstentions); $/query (all) doubles to $0.00188; p95 10.5 → 25.0 s. Verifier cost itself ≈ $0.062/75 q (split $0.048, entail $0.014).
  - **Bug found:** 10 of 11 "corrections" damaged correct answers: dates (12/31/2017, 2017-01-31), durations ("3-year") and formula constants ("× 100") were read as amounts and rewritten to fact values. ⚠ appeared in 57/75 answers. Fixed: dates masked, durations and formula constants skipped, corrections only for the same kind of quantity within 2× of the target, amount-free numeric claims checked as text. Offline replay on run 16's stored claims: 0 damaging corrections remain. Rerun needs approval (≈ $1.75).
- 2026-12-12 — **Run 15, facts route + calculator (dev):** numeric match 0.269 → **0.885** [0.73, 1.00], correct 0.387 → **0.707** [0.60, 0.80] vs the stage-3 base (intervals don't overlap); abstained 0.49 → 0.15; faithfulness 0.900. By type: metrics-generated questions 0.92 correct. $/query (all) $0.00095, p95 10.5 s. Page R@5 0.46 (router sub-questions change retrieval slightly).
  - Before it: a facts-route attempt crashed on a 9-fact plan (schema cap made the SDK raise); fixed by moving list caps into code + a provider safety net.
  - The verifier run (16) then failed: **Anthropic credit balance too low**. Not logged; partial spend.
- 2026-12-12 — Stage-3 dev runs started (approved #21), then **stopped over budget**:
  - Smokes 10–13. Smoke 12 showed the verifier abstaining on 5/5 good drafts; fixed (table cells with a stated unit, facts as entailment evidence, abstain only on contradiction or an uncheckable core number); re-smoke 13: correct 3/5, abstained 1/5.
  - Run 14 (stage-3 base, citation ids only): page R@5 0.480, correct 0.387 vs row 2's 0.453 (abstained 0.49 vs 0.43): the stricter cite-only prompt makes Haiku abstain more. Faithfulness 0.844.
  - The faithfulness judge cost $0.72/run, not the estimated $0.15 (Sonnet reads every excerpt and lists each claim). The facts-route run was stopped part-way (not logged). Spend for #21 ≈ $1.7–2.0 vs ≈ $1.40 approved. Asked the user how to continue.
  - User chose to continue as configured (faithfulness on both remaining rows, ≈ $2.70 more).
  - Also: source brief fixed (cut-off sentence, stray "BM25"; byline already filled); Node v26 installed; README notes FinanceBench CC BY-NC 4.0; history force-pushed to GitHub.
- 2026-12-11 — Faithfulness (OPEN_QUESTIONS #20 option A) implemented behind `judge.faithfulness: true`, off in every config until approved; scores draft and final answer against the context the pipeline showed. **Stopped here:** the rest of stage 3 waits on OPEN_QUESTIONS #5, #20, #21, the 30 hand labels, and the test-split run after stage 2 (ADR 0022). 159 tests pass.
- 2026-12-11 — **Document metadata backfill** from the cached companyfacts (no new SEC requests, `facts/backfill.py`): 71/72 10-K/10-Q docs now have accession, filed date and period end, each written only when exactly one filing matches and its fiscal period end date appears on the document's cover page. 38,199 facts linked to their document. Existing values never overwritten.
  - **Finding:** ULTABEAUTY_2023_10K's own FinanceBench link is the 10-K filed in 2023 (Ulta's fiscal 2022, ended Jan 2023), so its `fiscal_period` "FY2023" (from the file name) is probably one year off. Left unchanged and reported; it matters for the year pre-filter and fact lookups on Ulta questions.
  - 8-Ks and earnings releases (12 docs) skipped: no XBRL fiscal tags to match.
- 2026-12-11 — Self-review fixes in the verifier: a small bare number can no longer "match" a large fact (no unit guessing under 3 significant digits, none for uncited facts); a mismatch is corrected only when exactly one cited value fits (percent ↔ calculation); form names, Item/Note/page references and days of the month are not treated as numbers; router table search is a separate toggle (off). 154 tests pass.
- 2026-12-11 — **Router, verifier, output contract, stage-3 pipeline** (code + offline tests; no paid runs):
  - `pipelines/verified.py`: route → `get_fact` + calculator (F#/K# ids in a `<facts>` block) → row-2 retrieval with citation ids → draft → verifier (split, numeric recompute, batched entailment, citation check, final ⚠ sweep) → 1 retry → abstain with what was searched. Returns a validated `Answer`.
  - Offline end-to-end tests on the real DB (scripted LLM, stored vectors): a wrong draft "$50.0 billion" for Nike FY2023 is corrected to "$51.2 billion [F1]" from XBRL; advice is refused without retrieval; an uncheckable core claim retries once, then abstains. 147 tests pass.
  - Configs for three cumulative dev rows (`verified_base`, `facts_route`, `facts_verifier`); waiting on OPEN_QUESTIONS #5, #20, #21. Harness now also reports `numeric_match_before_verifier` and `usd_per_query_all` (flagged in #20).
  - Judge calibration sheet prepared: 30 dev answers, one per question, 10 per judge verdict, blind (key gitignored).
  - Implementation choices: numbers matching a cited excerpt count as verified (noted on the claim); a number that cites a fact but disagrees is corrected to the fact; numbers never claimed get ⚠ by the sweep; non-exact claim quotes never cover numbers; abstain only when the core claim is unsupported/unverified after the retry.
- 2026-12-11 — **Facts tools:** alias map, period normalization, `get_fact`, `calculator`. 124 tests pass.
  - Spot checks: 16/16 known values right, including Nike FY2023 (Jun–May) $51,217M, Best Buy FY2023 (ends 2023-01-28) $46,298M, Foot Locker FY2022 (ends Jan 2023) $8,759M, Pfizer Q2 2023 3-month $12,734M vs 6-month $31,015M.
  - FY2022 coverage over 32 companies: Revenue, NetIncome, TotalAssets, OperatingCashFlow, EPSDiluted 32/32; OperatingIncome 26; CapEx 29; CostOfRevenue 25; Inventory 22→25 with added aliases; LongTermDebt 23; GrossProfit 16 (many filers don't report a gross-profit line). Banks have no current assets/COGS.
  - Implementation choices: fiscal period end dates come from each company's own 10-K/10-Q tags (no calendar inference); default policy returns the value as first reported, with `policy="latest"` and `as_reported_in=<accession>`; Q4 3-month values are not derived (the calculator does that, visibly); near-miss tags are deliberately not aliased.
  - Commit history rewritten to drop the Claude co-author trailer (user request); old→new SHAs in `evals/REWRITTEN_SHAS.md`; `backup/*` branches kept; remote not force-pushed.
- 2026-12-11 — **Facts loaded:** 33 SEC requests (tickers + 32 companyfacts, ≤5/s, cached in `data/raw/sec/`); 897,430 facts for 32/32 companies, every entityName verified; spot check 3M FY2022 Revenues = $34,229M (10-K 0000066740-23-000014). Later filings' restatements kept as separate rows (e.g. 3M FY2022 revenue shows $26,161M in the FY2024 10-K after the Solventum spin-off). Implementation: hand-maintained ticker map with fallback CIKs for Activision (delisted), Block (ticker now XYZ), Foot Locker.
- 2026-12-11 — Stage order changed (ADR 0022): stage 3 starts now on row-2 retrieval; stage-2 retrieval rows resume later.
- 2026-12-10 — **Stage 2 dev runs** (approved spend; total ≈ $1.83 of ≈ $2.04, index builds included):
  - Row 2 struct-384 + headers (run 5): page R@5 0.327 → 0.493, correct 0.360 → 0.453 vs naive; cheaper and faster.
  - Row 3 parent–child (run 7): page R@5 0.413, correct 0.440 — no gain over row 2, higher cost and p95 (6.0 s).
  - Size variants (runs 8, 9): 256 → 0.473 / 0.400; 512 → 0.480 / 0.427 (page R@5 / correct). 384 stays the default.
  - Smoke runs 4 and 6 passed. Several runs failed mid-build on OpenAI 429s (concurrent builds) and DNS outages; builds resume per document, so runs now go one at a time.
- 2026-12-08 — **Ingestion check PASS** on all 84 FinanceBench docs (Docling batch done, 12,013 pages):
  - 84/84 ingested with pages intact; 0 gold evidence pages missing; table header spot check 20/20; second run 84/84 unchanged; 0 units quarantined.
  - **Ingest v2** (`da5dfce`): Item lines that Docling labels as text become headings (not TOC lines ending in a page number); scale notes are no longer headings; tables without their own scale take the last scale note in their Item (`scale_source: "section"`). Tables with no scale: Costco 84% → 18%, Boeing 70% → 9%.
  - Note: WALMART_2019_10K has 32 empty pages; they are blank in the PDF itself (checked with PyMuPDF).
  - **Metadata gaps:** FinanceBench gives no filed date, accession number or period end for most docs; filling them needs SEC EDGAR lookups (outward-facing, not done). `period_end` is never guessed.
  - First smoke run failed on a transient OpenAI connection error before embedding anything (no cost); rerun.
- 2026-12-08 — Stage 2 ingestion + retrieval code (no paid runs yet):
  - **Decisions:** quarantine JSONL (ADR 0017); `chunks.meta` (ADR 0018); reranker/bm25s deps with conditions (ADR 0019); spend approved per run (ADR 0020); FTS indexes context header (ADR 0021).
  - **Ingestion:** fetch (allowlist, rate limit, skip-on-same-hash); Docling parse cache (OCR off, ~0.7 s/page on 8 CPU threads, batch running); clean/dedupe/section paths/tables/metadata/injection scan → pages in DB + units in `data/derived/units/`. Re-run is a no-op on the 16 docs ingested so far; table spot check 20/20 on the partial set (full check pending the batch).
  - **Retrieval code:** structure chunker + context headers, parent–child, SQL pre-filters (iterative scan), FTS, RRF, BM25 (eval-only), query transforms, two-stage, context assembly; all config toggles in `pipelines/rag.py`. 88 tests pass.
  - **Filter extraction on dev:** 0 wrong entity/year filters; 6/75 questions name no company (no filter).
  - **Implementation choices:** naive index now chunks raw PyMuPDF text (pages hold Docling text after stage-2 ingest); page dedupe is within a document only (cross-document dedupe would hide gold pages); quarantined text is also kept out of `pages.text_clean`; `pages.render_path` stays null until the stage-4 evidence view renders pages on demand; BM25 runs unstemmed (no PyStemmer).
  - **Approved spend:** rows 2–3 index + dev, two size variants, smoke runs (≈ $2.04).
- 2026-12-08 — Stage 2 started on branch `stage-2-ingestion-retrieval`:
  - **Decisions:** Docling with OCR off (ADR 0014); schema additions bbox/parent_id/render_path (ADR 0015); Docling cache by raw_hash (ADR 0016).
  - **Schema migration** `68fcf182851b`: concept_aliases table + the three ADR 0015 columns; upgrade/downgrade round-trip and `alembic check` clean. 23 tests pass.
  - **Implementation choices:** concept_aliases columns are `canonical, alias, source (xbrl|fir), note`, unique on (source, alias) — the brief names the table but not its columns; FK named `fk_chunks_parent_id` so downgrade works.
- 2026-12-07 — **Stage 1 done.** Live runs completed:
  - Smoke-tested all providers: Haiku, Sonnet structured output, OpenAI embeddings.
  - **Fixes:**
    - `AnthropicProvider` now reads the key from `.env`.
    - NUL bytes are stripped from PyMuPDF text, because Postgres rejects them.
  - **Naive dev (run 2):**
    - Page R@5 0.327 [0.23, 0.43]; Doc R@5 0.880
    - Correct 0.360; Abstained 0.560
    - Numeric match 0.231 (n=26)
  - **Naive test (run 3):**
    - Page R@5 0.300 [0.21, 0.40]; Doc R@5 0.867
    - Correct 0.400; Numeric match 0.459 (n=37)
  - **Cost and speed:** $0.0006/query; judge about $0.21 per 75 questions; index build about $0.19; p95 latency about 5 s.
  - **Implementation choice:** the ablation table lives in `evals/ABLATION.md`, because BRIEF.md is frozen.
- 2026-12-07 — Stage 1 build:
  - **Decisions:** MVP line confirmed (end of stage 4); stage-1 dependencies approved (ADR 0012); split 75/75 (ADR 0013).
  - **FinanceBench:** 150/150 questions usable; 84 PDFs, 12,013 pages; evidence pages are 0-based (mean overlap 0.985 vs about 0.3 for ±1).
  - **Code:** metrics, judge, provider, naive index/retrieval/pipeline and runner written. 21 tests pass; ruff and mypy are clean.
  - **Implementation choices:**
    - naive chunks are cut within each page, so each chunk has one page_id as in the brief's schema;
    - code lives in `src/tieout/{evals,pipelines}`, while eval data and docs live in `evals/`.
  - **Blocked:** live runs, by the Anthropic credit balance and the missing OpenAI key.
- 2026-12-07:
  - Read the brief (rev 52).
  - Scaffolded CLAUDE.md, BRIEF.md, TASKS.md, OPEN_QUESTIONS.md and ADRs 0000–0011.
  - The user approved ADRs 0007–0011.
