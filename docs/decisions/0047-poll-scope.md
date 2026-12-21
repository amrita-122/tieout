# ADR 0047: First-poll scope: the next comparable filing for a few watchlist companies

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
The corpus ends around 2023. A naive poll would find years of newer filings for all 32 companies.

## Options
1. Mark 3–4 companies as the watchlist. The first poll ingests only the next comparable 10-K after the latest corpus 10-K; after that, a per-entity cursor.
2. Set the cursor to the first poll date, so only filings published afterwards are ingested.

## Decision
Option 1. The first poll ingests one filing per watchlist company, e.g. Corning FY2023, which pairs with Corning FY2022 in the corpus. After that, `entities.poll_cursor` moves forward, and only newer filings are ingested.

## Consequences
- The live poll is still subject to ADR 0041: the user approves it first, with a cost estimate of ≈ $0.10 per filing.
