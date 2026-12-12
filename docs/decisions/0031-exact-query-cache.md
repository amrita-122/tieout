# ADR 0031: Exact normalized-query cache first; no semantic layer for now

- **Status:** accepted
- **Date:** 2026-12-12
- **Decided by:** the user (2026-12-12), OPEN_QUESTIONS #1

## Context
The brief's production layer (stage 5) includes a semantic cache. Questions such as "gross margin" and "operating margin" embed close together, so a similarity-threshold cache could return the answer to a *different* question. The brief's entity/period/ACL key does not prevent this, and for a product whose value is verified numbers, a wrong cache hit is worse than a miss.

## Options
1. Exact cache only: key on the normalized query plus entity, period, acl_scope and index_version.
2. Exact cache, plus a semantic layer behind a high threshold with a measured false-hit rate.
3. Semantic cache as in the brief.

## Decision
Option 1. Stage 5 builds an **exact cache** keyed on:
- the normalized query text,
- entity,
- period,
- `acl_scope` (a CLAUDE.md invariant: cache keys always include it),
- `index_version` (so a re-index never serves stale answers).

The cache is invalidated when a document changes. There is **no semantic layer** in stage 5. Adding one later is a new decision, and would come with a false-hit probe set.

## Consequences
- TASKS.md stage 5: the "semantic layer" task is removed. The exact cache and invalidation tasks stay.
- This deviates from BRIEF.md ("semantic cache"); this ADR overrides it.
- The hit rate will be lower than with a semantic cache, but every hit is correct by construction.
