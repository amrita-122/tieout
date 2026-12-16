# ADR 0044: ACL roles: nested scopes, HMAC-signed role cookie

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
BRIEF › Access control: there is no login. A role switcher picks public, analyst or internal, and the role is passed as a signed session value. The roles' nesting and the signing method were not specified.

## Options
1. Nested scopes with an HMAC cookie.
2. Separate scopes (each role sees its own scope plus public).

## Decision
Option 1:
- public → {public}; analyst → {public, analyst}; internal → {public, analyst, internal}.
- The role travels in a cookie signed with stdlib `hmac` (SHA-256), using `SESSION_SECRET` from `.env`. An unsigned or tampered cookie falls back to public.
- The server maps role → scopes. The scopes go into every SQL query as a pre-filter (ADR 0003); the model never sees or sets them.

## Consequences
- `acl_scopes` is plumbed through retrieval, the investigator, the digest, the API and the cache keys.
- SYNTHETIC analyst and internal documents carry canary facts for the leak eval. A leak fails CI.
