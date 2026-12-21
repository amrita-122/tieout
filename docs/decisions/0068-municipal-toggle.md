# ADR 0068: `municipal` toggle for the router and chat agent

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (OPEN_QUESTIONS #51, option B)

## Context
The dev smoke runs on the municipal set (runs 97–99, 5 questions each) showed that the
stack tuned on FinanceBench is SEC-only in three places:
- the router prompt ("SEC filings (10-K, 10-Q …)");
- the router's concept list and plan check;
- the chat agent's `get_fact` / `compare_periods` concept enum.

3 of 5 questions were refused as out of scope, so the FIR facts were never used.

## Options
1. Run as frozen: a pure transfer number, but it mostly measures the scope gap.
2. A `municipal` config toggle, reporting both the as-is rows and the toggle rows.
3. Toggle rows only.

## Decision
Option 2. A config toggle `municipal: true`. When code matches a municipality
(entities.entity_type = 'municipality') in the question, the router and the agent get
a municipal variant. The variant covers:
- the scope: Ontario municipal audited statements and budget books;
- the concepts: those with a FIR tag (`concepts_for("municipality")`);
- the unit: CAD;
- the wording of the fact tools: FIR rather than XBRL.

Questions about companies, and every config without the toggle, get byte-identical
prompts and schemas, so no FinanceBench row changes.

The variant is written from the FIR concept map and the brief, not iterated on
municipal dev scores: one dev run checks that it works, then test.

Table rows:
- As is: naive, `facts_verifier_final` and `chat_agent` (no faithfulness on test).
- Toggle: `facts_verifier_final_municipal` and `chat_agent_municipal` (faithfulness on test).

Within the $5 cap of ADR 0062 (est. ≈ $4.7).

## Consequences
- `pipelines/router.py`, `agents/chat.py`, `agents/tools.py` and `pipelines/{verified,chat}.py` gain a
  domain switch; two new configs. One technique = one toggle = these two rows.
- ADR 0067's three-row table becomes five rows.
- Later: the toggle could become the default once municipalities are a supported domain
  (needs a FinanceBench re-run to show no change).
