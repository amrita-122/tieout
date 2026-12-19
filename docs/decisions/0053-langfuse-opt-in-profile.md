# ADR 0053: Langfuse in an opt-in Compose profile

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #35, option A)
- **Amends:** ADR 0042

## Context
Self-hosted Langfuse (v4) is 7–8 services: web, worker, an optional AI gateway, ClickHouse, MinIO, Redis and Postgres. Its docs recommend at least 4 cores and 16 GiB of RAM, which is heavier than ADR 0042 assumed.

## Decision
- The Langfuse services go in the Compose profile `observability`, following the official compose file.
- They start only with `docker compose --profile observability up -d`.
- Ports bind to 127.0.0.1 and avoid the app's ports.
- Secrets live in `.env`.
- The AI gateway is left out, since it isn't needed for tracing.
- Tracing (`obs/trace.py`) stays a no-op until `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` are set.

## Consequences
- The app, tests and CI never need Langfuse.
- Traces stay on this machine. Nothing is sent to a third party.
