# ADR 0042: Stage-5 tooling: Playwright + Chromium, self-hosted Langfuse, GitHub Actions

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
Stage 5 needs three tools:
- HTML → PDF rendering of live filings (ADR 0009);
- tracing per stage (BRIEF › Observability);
- CI with lint, types, tests and an ACL-leak check.

## Options
For each tool: add it now, or defer it.

## Decision
All three are approved:
- **Playwright (Python) + Chromium**: headless print-to-PDF of HTML filings. The browser download (≈ 150 MB) is local only.
- **Langfuse, self-hosted** in Docker Compose (local, free; no cloud account), plus the `langfuse` Python SDK.
- **GitHub Actions**: `.github/workflows/ci.yml` runs lint, type-check, unit tests and the ACL-leak check. Nothing is pushed by Claude, so CI runs only when the user pushes. The dev-subset eval gate needs an API key stored as a repo secret, and that is asked about separately.

## Consequences
- Langfuse v3 self-hosting needs extra containers besides its web app: ClickHouse, Redis and S3-compatible storage (MinIO). Before writing the Compose file, check the current self-hosting docs. If the footprint turns out heavier than expected, raise that with the user before adding it.
- Tracing is optional at runtime (`LANGFUSE_*` unset → no-op), so tests and eval runs work without the stack.
