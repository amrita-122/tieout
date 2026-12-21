# ADR 0065: FIR facts in the existing facts columns

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (OPEN_QUESTIONS #47)

## Context
The facts table (ADR 0023) was designed for XBRL with `source` already allowing `fir`. FIR has no accession numbers, filed forms or fiscal quarters.

## Options
1. Existing columns, no migration.
2. Migration adding `entities.munid`.

## Decision
Option 1: `source='fir'`, `unit='CAD'`, `form='FIR'`, `fy`=year, `fp='FY'`, `period` = calendar-year duration, `accession_no` = `FIR{year}-{MUNID}`, `source_ref` = schedule/line/column. MUNID map in `facts/fir.py`. Municipal documents use `documents.form` = `FS` / `BUDGET`.

## Consequences
- No schema change; the unique key (entity, concept, period, unit, accession_no) makes reloads idempotent.

## Note (2026-12-20, implementation)
`documents` has no `form` column; the municipal document kind is stored in the existing `documents.doc_type` (`FS` / `BUDGET`), the column that already holds `10-K` / `10-Q`. Same intent, no schema change.
