# ADR 0007: LLM provider: Anthropic

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
The brief says 'a small, cheap model for generation; a stronger model as judge' but names no provider.

## Decision
Anthropic: **Claude Haiku 5.5** (`claude-haiku-5-5`) for generation, and **Claude Sonnet 5.5** (`claude-sonnet-5-5`) as the judge, both behind one provider interface (`src/tieout/llm/`) so they can be swapped. Embeddings stay on OpenAI text-embedding-3-small, because Anthropic has no embeddings API.

## Consequences
Two API keys (ANTHROPIC_API_KEY, OPENAI_API_KEY). Check current model IDs and pricing in the official docs at stage 1. Any change of model is a new ADR.
