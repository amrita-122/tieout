# ADR 0029: ULTABEAUTY_2023_10K fiscal_period stays FY2023

- **Status:** accepted (amended 2026-12-12 after the dev-only check: no change)
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #29

## Context
`ULTABEAUTY_2023_10K` is the 10-K filed in 2023 for Ulta's fiscal 2022 (ended January 2023). Its `documents.fiscal_period` says "FY2023", taken from the FinanceBench file name. The year pre-filter matches on this field.

## Options
1. Set it to FY2022 from the XBRL-matched period end (derived DB row only).
2. Leave it and record it as a known failure.

## Decision
Option 1, after checking (on **dev questions only**) what FinanceBench questions about this document mean by their year. The raw file and the FinanceBench file name stay unchanged. The change is made by a logged, idempotent script and recorded in the session log.

## Consequences
The year pre-filter treats the document as fiscal 2022. If the dev questions show FinanceBench means "FY2023" in a way that conflicts, the decision is brought back to the user before any change.

## Amendment (2026-12-12): the check reversed the decision
The dev-only check found that FinanceBench's gold answers define the year explicitly: "FY2023 refers to the 12 months ended on January 28, 2023 (although the company refers to this period as its fiscal 2022)" (dev questions 00603, 00605, 00606). This is the end-year convention already used for Best Buy and Walmart. Relabelling to FY2022 would make the year pre-filter drop the gold document on all 5 dev Ulta questions. The user chose to keep **FY2023**, so no data was changed. The earlier "probably one year off" note (session log 2026-12-11) was wrong.

Side note: Ulta's XBRL `DocumentFiscalYearFocus` is 2022 for this filing, so a facts lookup for "Ulta FY2023" has to resolve by period end, not by the company's own fiscal-year tag. That belongs to stage 3 and is checked separately.
