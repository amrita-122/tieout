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

### 7. pgvector version on RDS (stage 8)
Iterative index scans, used for filtered top-k, need pgvector 0.8 or later.
- **Recommendation:** pin pgvector ≥ 0.8 locally and confirm RDS support before stage 8. Fallback: raise `ef_search` / over-fetch k.

### 22. Verifier: which claims get ⚠ (stage 3)
Run 17 (dev): the fixed verifier does no damage but adds no measurable gain (correct 0.693 vs 0.707, faithfulness 0.904 → 0.907) and puts ⚠ on 66 of 75 answers. 97 claims were "unsupported"; 69 of them cite nothing (the model's own reasoning, e.g. "gross margin isn't meaningful for a bank"), so they can never be checked. A warning on almost every answer tells the reader nothing.
- **A. Keep as is.** Every unchecked claim gets ⚠. Strictest; noisy.
- **B. ⚠ only on numbers and cited claims (recommended).** Numbers stay strict (the BRIEF invariant: no unverified number without ⚠). An uncited narrative claim gets no ⚠ but is shown as "reasoning, not from the filings" in the evidence panel. A cited claim the excerpts don't support still gets ⚠. Code-only change; check it by replaying run 17's stored verdicts (free), then one dev rerun (≈ $0.35 without faithfulness, ≈ $1.75 with).
- **C. Have the generator cite or drop every claim.** A prompt change; more abstentions likely (run 14 showed stricter citing prompts raise abstention).
Recommendation: B. It touches how warnings are shown (guardrail-adjacent), so it needs your OK.

## Resolved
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
