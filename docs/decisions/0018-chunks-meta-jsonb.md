# ADR 0018: `chunks.meta jsonb` for table and chunk metadata

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #13

## Context
The brief says table caption, units/scale and period columns are stored "as metadata", but `chunks` has no metadata column.

## Options
1. `chunks.context_header` text only: no schema change, but stage 3 would re-parse text.
2. Add `chunks.meta jsonb`.

## Decision
Option 2. `chunks.meta` holds structured metadata such as `{caption, units, scale, period_columns, row_range, table_id}` for tables and `{heading_level, …}` for text. The context header still carries a readable copy.

## Consequences
New migration in stage 2. Stage 3 verification may read `scale`/`units` from here.
