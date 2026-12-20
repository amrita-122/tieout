# ADR 0056: MCP API keys as hashes in .env

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #42, option A)

## Context
BRIEF: MCP auth is an API key mapped to a role, and the role decides the ACL scope. BRIEF's data model has no table for keys.

## Options
1. SHA-256 hash → role pairs in `.env` (`MCP_API_KEYS`).
2. A new `api_keys` table.

## Decision
Option 1. The client's config passes the raw key (`TIEOUT_MCP_KEY`); the server hashes it and looks up the role. Keys are random 256-bit values, so a plain SHA-256 is enough.

## Consequences
- No schema change.
- A missing or unknown key stops the server: there is no fallback to the public role.
- Revoking a key means removing its line from `.env` and restarting the server.
- Over stdio, the caller runs on the same machine and could read `.env` itself. The key selects the role; it does not protect against the machine's own user. That changes with remote access (stage 8).
