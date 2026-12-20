# ADR 0064: Stage-7 sources and allowlisted hosts

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (OPEN_QUESTIONS #46, option A)

## Context
Stage 7 fetches FIR CSVs from the Ontario EFIS site and PDFs from four city websites. Fetching is restricted to allowlisted hosts (`ingest/fetch.py`), and UI links to allowlisted domains (`web/src/sanitize.ts`, `guard/sanitize.py`).

## Options
1. Add the hosts to the fetch allowlist, and the four city domains to the UI link allowlist.
2. Fetch allowlist only.

## Decision
Option 1. Hosts: `efis.fma.csc.gov.on.ca` plus the exact hosts of the city PDF URLs (burlington.ca, oakville.ca, stcatharines.ca, niagarafalls.ca and subdomains actually used). No new dependency (stdlib `csv`).

## Consequences
- Same per-host rate limit and immutable raw cache as SEC fetches; source_url and retrieval date recorded.
- UI links: https only, exact domain or subdomain match; tests updated.
