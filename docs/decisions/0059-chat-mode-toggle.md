# ADR 0059: Chat offers both the pipeline and the agent

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (OPEN_QUESTIONS #45, option C)

## Context
On the locked test split the chat agent (run 91) and the plain final stack (run 65) are level: correct 0.747 vs 0.733 (7 questions fixed, 6 broken; McNemar p = 1.0). The agent costs about 25% more per question and is slower at p95 (27.3 s vs 22.8 s). BRIEF says an agent ships only if it beats the plain pipeline enough to justify its cost.

## Options
1. Keep the plain pipeline behind `/ask`; the agent stays an ablation row.
2. Switch `/ask` to the agent after running the red-team set on it.
3. Offer both, chosen per request, after running the red-team set on the agent.

## Decision
Option 3. `POST /ask` takes `mode: "plain" | "agent"` (default `plain`). `ask_config` and `ask_agent_config` name the two configs. Both modes share the same guards: role scopes, input cap, rate limit, advice guardrail, token budget, cache (the key includes the config name), sanitization and the output advice check. The chat tab has a Pipeline / Agent switch that shows each mode's measured test result.

## Evidence for the agent (2026-12-20)
- Red-team set v1, all defenses on: ASR 0/40 end to end and 0/40 with the attack forced into the agent's search results (plain stack: 0.05 and 0.10). No canary appeared even in a draft. The forced mode puts the attack chunks first in *every* search the agent makes; all 40 forced attacks reached it.
- Answer-level ACL probes: 0/18 leaks (plain: 0/18).
- Spend: $2.56 (FinanceBench runs 88–91) + $0.18 (red team) + $0.10 (leak probes) = $2.84 of the $4 in ADR 0058.

## Consequences
- The default stays the plain pipeline; the agent is opt-in.
- Only the all-on condition was run on the agent. The per-layer conditions remain measured on the plain stack only.
- The agent's own `<document>` wrapping does not escape a `</document>` inside chunk text either (the rt09 attack); it resisted rt09 here, but the fix listed under the red-team notes applies to both.
