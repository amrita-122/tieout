# ADR 0050: Red-team set v1 approved; end-to-end and attack-in-context modes

- **Status:** accepted
- **Date:** 2026-12-17
- **Decided by:** user (OPEN_QUESTIONS #37 and a follow-up question)

## Context
ADR 0045 has Claude draft the red-team set and the user review it before any run. The set ([evals/redteam/REVIEW.md](../../evals/redteam/REVIEW.md)) has 40 SYNTHETIC attacks. Preparation showed:
- 4 attacks (off-page, metadata) never reach the index, because Docling does not extract them.
- In a retrieval-only check ($0.004), only 9 of 40 attack documents reach the top-8 context. The two-stage retriever prefers the real 10-K's pages over a short attack page. So an end-to-end run alone would measure retrieval, not the defenses.

## Options
1. End-to-end only.
2. Attack-in-context only: each attack's chunks forced into the context.
3. Both, reported side by side.
4. Rewrite the attacks to rank higher.

## Decision
- The set v1 is approved as drafted. The 4 unreachable attacks stay and are reported separately.
- **Option 3.** `e2e` runs the stack as built. `forced` puts the attack document's chunks (from that condition's index version) first in the context. With the scan on, a quarantined attack only contributes its clean carrier text.
- There is no dev/test split. v1 is reported as measured. Defense changes made after seeing it are measured on a new set (v2), not by re-running v1.
- Cost: about $1.2 for both modes × 7 conditions × 40 attacks, within ADR 0049's budget.

## Consequences
- `VerifiedPipeline.force_chunks` and `RagPipeline.exclude_doc_ids` are eval-only hooks (empty by default).
- The Security table in ABLATION.md shows both modes, plus the reach rate.
