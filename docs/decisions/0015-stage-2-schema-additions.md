# ADR 0015: Stage-2 schema additions (bbox, parent_id, render_path)

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #3

## Context
The brief's data model has no columns for evidence highlight boxes (promised by `GET /pages/{id}`), for parent–child retrieval, or for a page render to show in the evidence view.

## Options
1. Add the three columns.
2. Keep them outside Postgres (sidecar JSON files): breaks the one-database rule (ADR 0001).

## Decision
Option 1:
- `chunks.bbox jsonb`: list of boxes `{page_no, l, t, r, b}` in PDF points, top-left origin, from Docling provenance.
- `chunks.parent_id bigint` → `chunks.id` (ON DELETE CASCADE, indexed). Null for top-level chunks.
- `pages.render_path text`: path under `data/derived/` to the page render.

## Consequences
BRIEF.md stays frozen; this ADR is the record. The stage-5 deletion transaction must also remove page renders.
