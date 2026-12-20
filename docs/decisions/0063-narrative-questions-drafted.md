# ADR 0063: Municipal narrative questions drafted by Claude, reviewed by the user

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (stage-7 planning)

## Context
BRIEF › Evaluation: the municipal set has "~30 hand-written narrative Qs", gold labels "your labels".

## Options
1. Claude drafts each question with a gold answer and page refs; the user approves or edits each one on the `/label` page.
2. The user writes them all.

## Decision
Option 1. A question enters the set only after the user approves it.

## Consequences
- Risk: Claude-drafted questions may suit the system. Mitigation: drafts are written from the PDFs before any municipal run, no system output is shown while drafting, and the user's edits are final.
- The `/label` page gains a narrative-question sheet (label columns only, as in stage 4).
- Deviation from BRIEF's "hand-written": noted here; BRIEF stays frozen.
