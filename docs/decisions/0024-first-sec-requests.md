# ADR 0024: First live SEC requests (XBRL companyfacts)

- **Status:** accepted
- **Date:** 2026-12-11
- **Decided by:** user

## Context
The stage-3 XBRL loader needs SEC data. Contacting SEC is outward-facing (CLAUDE.md decision gate). The User-Agent was approved earlier and lives in `.env` as `SEC_USER_AGENT`.

## Options
1. Approve ~33 requests now: `company_tickers.json` (www.sec.gov) once, then one `companyfacts/CIK##########.json` (data.sec.gov) per FinanceBench company.
2. Build offline on a fixture and ask again before any live request.

## Decision
Option 1. Requests use `SEC_USER_AGENT` from `.env` only (never logged or committed), at most 5 requests/s, and raw JSON is cached under `data/raw/sec/` and not re-fetched while cached.

## Consequences
- Any other SEC request (submissions, filing documents for stage 4, refreshes) is asked separately.
