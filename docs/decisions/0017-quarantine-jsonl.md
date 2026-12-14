# ADR 0017: Stage-2 injection scan writes quarantined chunks to JSONL

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #12

## Context
The brief says chunks flagged by the ingestion injection scan are "quarantined, not indexed", but the data model has no place for them.

## Options
1. JSONL file per document under `data/derived/quarantine/`; no schema change.
2. A new `quarantine` table (schema change).

## Decision
Option 1. Flagged chunks are written to `data/derived/quarantine/<raw_hash>.jsonl` with the rule id that fired, and are never inserted into `chunks`. The stage-2 rule set is simple regexes: instruction phrases (e.g. "ignore previous instructions", "you are now", "disregard … instructions", "system prompt") and role tags (`<system>`, `[INST]`, `### Assistant:`). Hidden-text tricks are deferred to stage 5.

## Consequences
Revisit storage, rule set and measurement with the red-team set in stage 5. Injection docs never enter the clean benchmark corpus.
