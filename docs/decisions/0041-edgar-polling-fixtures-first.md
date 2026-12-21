# ADR 0041: EDGAR submissions polling is built against fixtures first

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
Stage 5 polls EDGAR submission feeds and downloads new filings. That is new SEC traffic beyond the XBRL requests approved in ADR 0024.

## Options
1. Build and test against recorded or synthetic feed files, with no SEC traffic; ask again before the first live poll.
2. Approve live polling during development under ADR 0024's limits.

## Decision
Option 1. No live SEC request is made in stage 5 until the user approves the first live poll. When it runs, ADR 0024's rules apply: `SEC_USER_AGENT` from `.env` only, at most 5 requests/s, and raw files cached and never re-fetched while cached.

## Consequences
- The poller takes an injectable fetcher; tests and dev use fixture JSON under `tests/fixtures/edgar/`.
- The stage's done-when ("a real new filing flows in automatically") needs that approved live poll.
