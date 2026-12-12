# ADR 0029: Correct the derived fiscal_period of ULTABEAUTY_2023_10K

- **Status:** accepted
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
