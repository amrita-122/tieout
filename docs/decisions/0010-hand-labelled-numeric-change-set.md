# ADR 0010: Numeric-change ground truth is hand-labelled

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
The brief auto-labels numeric changes and restatements from XBRL, but the detector also computes them from XBRL. Precision and recall would then measure the code against itself.

## Decision
Build a hand-checked set of about 100 numeric changes and restatements, verified against the filing text, across about 10 companies' consecutive filings. Risk-factor changes stay hand-labelled as in the brief. XBRL-derived labels are kept only as regression tests.

## Consequences
A few hours of user labelling in stage 4. Claude prepares candidates and a labelling sheet. Precision and recall are reported only against the hand labels.
