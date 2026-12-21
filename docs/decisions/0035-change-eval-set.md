# ADR 0035: Change-report scope and the planted-change eval set

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** the user (2026-12-15)

## Context
Stage 4 runs on the static corpus (no new EDGAR fetches before stage 5). The comparable-filing rule needs the previous filing of the same form and period type, and many FinanceBench filings have gaps (e.g. Nike FY2021 → FY2023). ADR 0010 asks for about 100 hand-checked numeric changes and restatements over about 10 companies, plus hand-labelled risk-factor changes. Thresholds must be tuned on dev and reported on a locked test split.

## Options
1. Reports only where the previous comparable filing is in the corpus; split by company 5/5; ~100 numeric rows; risk-factor labels on 4 pairs.
2. Same scope, smaller labelling load (~60 numeric rows, 2 risk pairs).
3. Fetch the missing prior filings from EDGAR (pulls stage-5 work forward: SEC requests, HTML → PDF rendering).

## Decision
Option 1.
- **Scope:** change reports for filings whose immediately preceding comparable filing is in the corpus: 15 consecutive 10-K pairs across 10 companies (Adobe, American Water Works, Coca-Cola, Corning, General Mills, Lockheed Martin, Nike, PepsiCo, Verizon, Walmart) plus the JPMorgan Q2 2022 → Q2 2023 10-Q pair.
- **Split:** by company, 5 dev / 5 test, seeded; JPMorgan assigned by the same draw. Locked by SHA-256 in `evals/LOCKED_TEST.md`.
- **Numeric labels:** one row per (pair, concept) for a fixed concept list, independent of materiality, so recall is not biased by the detector. Claude pre-fills values from XBRL and page numbers; the user checks each against the filing text. Gold "material move" and "restatement" labels are derived from the checked values by code.
- **Risk-factor labels:** Claude proposes the old ↔ new alignment for 4 pairs (2 dev / 2 test); the user corrects it and labels unchanged / minor / material / added / removed.
- XBRL-derived labels stay regression tests only (ADR 0010).

## Consequences
- Filings without an in-corpus predecessor get no report in stage 4 (they will once stage 5 polls EDGAR).
- The change-detection table reports precision, recall and F1 per change type plus the false-flag rate, on test, with small n; CIs are reported.
