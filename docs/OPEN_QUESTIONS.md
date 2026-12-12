# Open questions — decision queue

Items that need the user's decision. Claude adds questions here, the user answers, and the answer becomes an ADR before the item moves to Resolved.
Format: the problem, the options, Claude's recommendation, the stage where it blocks work.

## Open

### 1. Semantic cache false hits (blocks stage 5)
"Gross margin" and "operating margin" questions embed close together, so a similarity-threshold cache could serve the wrong answer. The entity/period/ACL key in the brief does not catch this.
- **Recommendation:**
  - Start with an exact cache keyed on the normalized query (plus entity, period, acl_scope and index_version).
  - Add the semantic layer only behind a high threshold.
  - Report its false-hit rate on a probe set.

### 2. Risk factors in 10-Qs (blocks stage 4)
Most 10-Qs only say "no material changes to risk factors", so risk-factor diffs are effectively a 10-K feature.
- **Recommendation:**
  - Scope the risk-factor eval to 10-K → 10-K.
  - For 10-Qs, show only any explicit updates they contain.
  - State this in the README.

### 5. Verifier cost and latency, and its entailment model (stage 3)
An LLM entailment check on every narrative claim multiplies calls per answer. The verifier also needs a model for claim splitting and entailment; ADR 0007 names Haiku for generation and Sonnet as the eval judge, but not this in-pipeline role.
- **Recommendation:**
  - Batch all claims of one answer into one entailment call (implemented: `verify/verifier.py`).
  - Claim split + entailment on **Haiku 5.5** (config `verifier.model`, `verifier.entail_model`). Sonnet stays the eval judge, so the grader is not the model that checks the pipeline's own claims. If faithfulness on dev is weak, try Sonnet for entailment as one extra dev row.
  - Measure $ and p95 with and without the verifier (the facts-route row vs the verifier row); decide the rest from the numbers.

### 7. pgvector version on RDS (stage 8)
Iterative index scans, used for filtered top-k, need pgvector 0.8 or later.
- **Recommendation:** pin pgvector ≥ 0.8 locally and confirm RDS support before stage 8. Fallback: raise `ef_search` / over-fetch k.

### 8. Brief cleanups (anytime)
The source doc has three small defects:
- a stray "BM25" in the lexical-search row;
- an empty byline;
- the constraint "Every stage ends in something demoable;" is cut off mid-sentence.

Separately, FinanceBench is licensed CC-BY-NC 4.0. That is fine for a portfolio, but the README must note it.
- **Recommendation:** fix the source doc when convenient; BRIEF.md already annotates these.

### 9. Local tooling (blocks stage 4 frontend)
Node.js and psql are not installed (Docker is).
- **Recommendation:** install Node LTS via Homebrew or nvm before stage 4. psql is optional (`docker exec` works).

### 20. Faithfulness metric, and two new reported fields (stage 3, eval metric)
The stage-3 done-when needs faithfulness before/after the verifier, but METRICS.md does not define it.
- **A (recommended):** faithfulness = share of an answer's atomic claims that its cited excerpts / facts support. The **eval judge (Sonnet 5.5)** splits each answer into claims and labels each supported / unsupported against the context the pipeline actually showed (excerpts + facts block), independently of the verifier's own split. Per-question score = supported / total claims (answers with no claims, e.g. abstentions, are excluded and counted). Reported on the draft (before) and final answer (after) of the same run. Extra judge cost ≈ $0.15 per 75-question run.
- B: Ragas faithfulness (adds a dependency).
- C: only report the verifier's own counts (verified / unsupported); cheaper, but the system grades itself.
Also added to the harness, without changing any existing definition (please confirm):
- `numeric_match_before_verifier`: the existing numeric-match metric applied to the pre-verifier draft (`info["draft"]`), same run.
- `usd_per_query_all`: every pipeline-side call per query (router, verifier, transforms included; judge and index build excluded). `usd_per_query` keeps its current definition (embed + generate), which would hide the router and verifier cost.

### 21. Stage-3 dev runs (stage 3, spend)
Three cumulative dev rows on row-2 retrieval (ADR 0022), one technique each:
1. `configs/verified_base.yaml`: citation IDs only (router and verifier off) ≈ $0.27;
2. `configs/facts_route.yaml`: + router, `get_fact`, calculator ≈ $0.29;
3. `configs/facts_verifier.yaml`: + claim verifier ≈ $0.32 (+ ≈ $0.15 if faithfulness A is approved).
Plus a 5-question smoke run before each (≈ $0.02 each). Total ≈ $0.95 (≈ $1.40 with faithfulness on all three).
- **Recommendation:** approve all three plus smokes; the test-split verifier row waits until stage 2 finishes (ADR 0022).

## Resolved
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
