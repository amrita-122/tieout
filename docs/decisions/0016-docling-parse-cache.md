# ADR 0016: Cache Docling output by raw_hash, resumable batch parse

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #4

## Context
Docling on CPU over 84 FinanceBench filings (~12,000 pages) may take hours.

## Options
1. Cache parsed output keyed by raw_hash; resumable batch.
2. No cache: every re-ingest re-pays the full parse.

## Decision
Option 1. The Docling document JSON is written to `data/derived/docling/<raw_hash>.json` (raw files stay immutable). The batch skips documents whose cache file exists, so an interrupted run resumes. Table-quality work is timeboxed as the brief says.

## Consequences
A Docling version or pipeline-option change must invalidate the cache: the cache key also records the parser config, and a mismatch triggers a re-parse.
