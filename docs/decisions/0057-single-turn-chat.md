# ADR 0057: Chat is single-turn

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #43, option A)

## Context
Chat could use earlier turns to answer follow-ups. The eval (FinanceBench) and the advice guardrail set v1 are both single-question.

## Options
1. Single-turn. Opening chat from a change line pre-fills the entity, period and change.
2. Short multi-turn: the last 3 turns rewrite a follow-up into a standalone question.

## Decision
Option 1.

## Consequences
- Each question is answered on its own; the UI says so.
- What is measured is what ships.
- Multi-turn would need a guardrail set v2 (advice split across turns) and a new decision.
