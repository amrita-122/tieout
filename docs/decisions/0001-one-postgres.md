# ADR 0001: One Postgres instead of a dedicated vector DB

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the project brief (rev 52)

## Context
The system needs vectors, lexical search, metadata, facts and jobs, at a small scale (about 84 filings plus a watchlist).

## Decision
A single Postgres with pgvector (HNSW, cosine), built-in full-text search, and a Postgres-backed job queue. No separate vector DB and no Redis.

## Consequences
There is one thing to operate, and ACL pre-filters stay in a single SQL query. Deployment needs pgvector on RDS (see OPEN_QUESTIONS #7).
