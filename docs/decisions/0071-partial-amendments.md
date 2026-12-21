# ADR 0071: Only a complete amendment supersedes its original

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user ("fix all", approving the recommended option A of OPEN_QUESTIONS #36)

## Context
BRIEF › Freshness says "an amendment replaces its original", and `changes/amend.py`
did exactly that. But many 10-K/As only add Part III (executive pay, governance) or
fix one exhibit. Superseding the full 10-K with one of those removes its MD&A and
financial statements from retrieval and change reports.

## Options
1. A: supersede only when the amendment is complete; a partial amendment stays active
   next to its original and is never a comparison base.
2. B: keep BRIEF's rule as is.

## Decision
Option A. An amendment is **complete** when its page count is at least 50% of the
original's, or its text has both an MD&A heading and a financial-statements heading
("Item 7. Management's Discussion and Analysis" and "Item 8. Financial Statements"
for a 10-K; Part I Items 2 and 1 for a 10-Q).

- Complete: unchanged behaviour (original `superseded`, `supersedes_doc_id` set,
  dependent reports listed for re-run).
- Partial: `apply_amendment` returns `partial=True`, sets no link and supersedes
  nothing. It stays active and indexed next to the original, so its Part III text is
  searchable.
- `changes/comparable.py`: a "/A" with no supersedes link while its original is still
  active is partial. It gets no change report and is never a comparison base. A lone
  "/A" whose original is not in the corpus is still used as before.

No schema change: "partial" is read from the existing `supersedes_doc_id` and status.

## Consequences
- Deviation from BRIEF ("an amendment replaces its original") limited to partial
  amendments; this ADR overrides BRIEF there.
- The corpus has no 10-K/A today, so no eval row or stored report changes. Tests:
  `tests/test_amend_db.py` (partial, complete by items, complete by pages),
  `tests/test_changes_comparable.py` (partial never a base or a report).
- Revisit if a live amendment is misclassified; the 50% ratio is a fixed rule, not tuned.
