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

### 3. Data-model gaps (blocks stage 2 migration)
The brief's schema has no columns for:
- (a) highlight bounding boxes for the evidence view, which `GET /pages/{id}` promises;
- (b) `chunks.parent_id` for parent–child retrieval;
- (c) a page render/PDF path.
- **Recommendation:** add `pages.render_path`, `chunks.parent_id`, and `chunks.bbox jsonb` (page coordinates).

### 4. Docling CPU parse time (stage 2)
About 84 filings of roughly 100–300 pages each could take hours on CPU.
- **Recommendation:**
  - Cache parsed output keyed by raw_hash.
  - Run parsing as a resumable batch.
  - Timebox table-quality work as the brief says.

### 5. Verifier cost and latency (stage 3)
An LLM entailment check on every narrative claim multiplies calls per answer.
- **Recommendation:**
  - Batch all claims of one answer into one judge call.
  - Measure $ and p95 with and without batching.
  - Decide the rest from the numbers.

### 6. MVP line (planning)
After ADR 0008, the first stopping point with the main product working is the end of stage 4.
- **Recommendation:** confirm the end of stage 4 as the MVP line. Stages 5–8 are upgrades.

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

### 10. SEC User-Agent contact string (blocks stage 3 / any EDGAR call)
SEC fair-access policy needs a descriptive User-Agent with contact info. Claude won't use personal details without the user's say-so.
- **Needed:** the exact string to use, e.g. `TieOut research project <contact>`. Store it in `.env` as `SEC_USER_AGENT`.

## Resolved
- **LLM provider** → Anthropic: Haiku 5.5 generates, Sonnet 5.5 judges. Decided 2026-12-07, [ADR 0007](decisions/0007-llm-provider-anthropic.md).
- **Stage order** → change report before production layer. Decided 2026-12-07, [ADR 0008](decisions/0008-stage-order-report-before-production.md).
- **Pages for HTML filings** → render to PDF with headless Chromium. Decided 2026-12-07, [ADR 0009](decisions/0009-html-filings-rendered-to-pdf.md).
- **Numeric-change ground truth** → a hand-labelled subset. Decided 2026-12-07, [ADR 0010](decisions/0010-hand-labelled-numeric-change-set.md).
- **Lexical search** → FTS ships, with a BM25 ablation row. Decided 2026-12-07, [ADR 0011](decisions/0011-fts-with-bm25-ablation.md).
