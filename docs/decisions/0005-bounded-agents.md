# ADR 0005: Bounded agents only, measured against a plain pipeline

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the project brief (rev 52)

## Context
Free-running multi-agent crews are a crowded pattern and add cost without proven accuracy.

## Decision
Only two agents: the change investigator and the chat agent. Both use LangGraph, read-only allowlisted tools, validated arguments, and step/token/time caps. Each is measured against a plain pipeline.

## Consequences
An agent stays only where it wins by enough to justify its cost. The trade-off is written in the README.
