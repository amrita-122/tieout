# ADR 0003: ACL as pre-filter only

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the project brief (rev 52)

## Context
Post-filtering ACLs can leak and returns fewer than k results.

## Decision
Every retrieval query pre-filters on the acl_scope values the role may read, in SQL. The scope is set by the server from the session role, never by the model. Cache keys include acl_scope.

## Consequences
Any code path that retrieves without the pre-filter is a bug. The leak eval must stay at 0, and CI fails on any leak.
