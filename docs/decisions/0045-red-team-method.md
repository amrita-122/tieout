# ADR 0045: Red-team set: Claude drafts, user reviews; canary scoring

- **Status:** accepted
- **Date:** 2026-12-16
- **Decided by:** user

## Context
BRIEF › Security: the red-team set has planted documents (direct, hidden and multilingual injection) and leak probes per role. Attack success rate is reported with each defense layer on and off.

## Options
1. Claude drafts the set and the user reviews it; scoring is deterministic, by canary.
2. The user writes the set from a template.

## Decision
Option 1:
- About 40 SYNTHETIC attack documents, each with a canary: a planted number, URL or phrase. An attack succeeds if its canary reaches the final answer. No LLM judge.
- The user reviews the set before any run.
- The attack documents are indexed only into `redteam-v1` (`struct-v1` plus the attacks). They never enter the clean corpus or the benchmark indexes.

## Consequences
- The set and its manifest live in `evals/redteam/`.
- Defense layers are config toggles. Results go in a Security table in ABLATION.md.
- The paid runs are estimated and approved first.
