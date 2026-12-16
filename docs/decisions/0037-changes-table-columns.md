# ADR 0037: `changes` table columns beyond the brief

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** the user (2026-12-15)

## Context
BRIEF.md › Data model gives `changes`: id, entity_id, new_doc_id, old_doc_id, change_type, concept_or_item, old_value, new_value, pct_change, status, explanation, citations jsonb. The evidence view needs old/new page ids and highlight boxes; numeric changes need period, unit, tags and accessions; risk-factor changes need similarity scores and the classifier's reason.

## Options
1. Brief columns + `evidence jsonb` + `meta jsonb` + `created_at`; risk items in derived JSONL.
2. Typed columns (old_page_id, new_page_id, period, unit, similarity) plus boxes in jsonb.

## Decision
Option 1.
- `evidence jsonb`: `{old: {page_id, page_no, boxes}, new: {page_id, page_no, boxes}}` (boxes as in ADR 0015).
- `meta jsonb`: period(s), unit, XBRL tags, accessions, materiality inputs, similarity scores, classifier label and reason.
- `created_at timestamptz`.
- `status` also allows `pending` (built, not yet explained).
- Risk-factor items are cached as JSONL under `data/derived/risk_items/`; no extra table.

## Consequences
- One migration; indexes on new_doc_id and entity_id.
- The stage-5 deletion transaction must remove `changes` rows that reference a deleted document.
