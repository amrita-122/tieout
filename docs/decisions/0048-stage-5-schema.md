# ADR 0048: Stage-5 schema: jobs, tombstones, cache_entries; entity poll cursor

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user (plan approval)

## Context
BRIEF's data model names `jobs`, `tombstones` and `cache_entries` as tables but does not list their columns. The poller also needs a cursor per entity.

## Decision
- `jobs`: id, kind, payload jsonb, dedupe_key (unique, nullable), status (queued/running/done/dead), attempts, max_attempts, run_after, locked_by, lease_until, last_error, created_at, updated_at.
- `tombstones`: id, document_id, raw_hash, title, entity_id, reason, counts jsonb, deleted_at.
- `cache_entries` (exact cache, ADR 0031; no query embedding): id, key_hash (unique), query_norm, entity, period, acl_scope, index_version, answer jsonb, source_doc_ids bigint[] (GIN), created_at.
- `entities`: poll_cursor date, last_polled_at timestamptz.

## Consequences
- One Alembic migration, with a round-trip test.
