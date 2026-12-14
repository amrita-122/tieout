# ADR 0023: Facts table columns beyond the brief

- **Status:** accepted
- **Date:** 2026-12-11
- **Decided by:** user

## Context
BRIEF.md › Data model gives facts: id, entity_id, concept, period, unit, value, scale, source, source_ref, filed_date, document_id, unique on (entity, concept, period, unit, document). Period normalization (3-month vs YTD, instant vs duration, non-calendar fiscal years) needs real dates, and provenance (BRIEF.md › Facts table) needs the form and accession number. Most XBRL filings are not in our document corpus.

## Options
1. Add typed columns. Pros: SQL on dates, clear provenance. Cons: schema beyond the brief.
2. Brief columns only, with dates/form/accession packed into `period` / `source_ref` text. Pros: no schema change. Cons: string parsing everywhere, no date indexes.

## Decision
Option 1. Keep every brief column; `period` is canonical text (`YYYY-MM-DD/YYYY-MM-DD` for durations, `YYYY-MM-DD` for instants). Add `period_start date null` (null for instants), `period_end date`, `form`, `accession_no`, `fy int`, `fp`, `frame null`. `document_id` is nullable. Unique on (entity_id, concept, period, unit, accession_no), so values restated in later filings stay as separate rows.

## Consequences
- Facts migration adds these columns; `source_ref` still holds a human-readable reference (e.g. `xbrl:us-gaap:Revenues accn=...`).
- `document_id` is set when the accession matches a document in our corpus.
- Stage 4 restatement detection reads the multiple rows per (entity, concept, period, unit).
