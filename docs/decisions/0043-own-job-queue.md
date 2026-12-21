# ADR 0043: Job queue is our own `jobs` table plus a worker

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user (OPEN_QUESTIONS #34)

## Context
Stage 5 needs background jobs: ingesting new filings, building reports and explaining changes. BRIEF allows a Postgres table plus a worker, or a library such as Procrastinate.

## Options
1. Our own `jobs` table (already in BRIEF's data model, managed by Alembic) and a worker using `SELECT … FOR UPDATE SKIP LOCKED`, with retries/backoff and stalled-job recovery. No new dependency.
2. Procrastinate: mature retries, locks, stalled-job recovery and built-in periodic tasks. But it adds a dependency, its own schema outside Alembic, and an async-first worker model.

## Decision
Option 1.

## Consequences
- We write and test the stalled-job recovery ourselves: a heartbeat/lease timeout, after which the job is reclaimed.
- Local scheduling of EDGAR polling is a small loop in the worker. On AWS, EventBridge triggers it (BRIEF).
