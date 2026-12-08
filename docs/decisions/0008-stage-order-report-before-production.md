# ADR 0008: Change report built before the production layer

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
In the brief's order, the main product (change report and evidence view) is stage 5, after the production layer (stage 4). So the 'complete enough to show after stage 4' milestone would have no main feature.

## Decision
Swap stages 4 and 5. New order: 1 eval harness → 2 ingestion + retrieval → 3 facts + verifier → **4 change report + investigator + evidence UI** → **5 production layer** → 6 chat + MCP → 7 municipal → 8 deploy.

## Consequences
The proposed MVP line is the end of the new stage 4 (OPEN_QUESTIONS #6). Stage 4 works on the static FinanceBench and XBRL corpus. Live polling, amendments, ACL roles and the red-team set arrive in stage 5. The weekly digest stays in stage 4 as file output only.
