# ADR 0069: Department renames in retrieval (`retrieval.department_aliases`)

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user ("do stage 7 complete"; the rename map was confirmed by the user, and the stage-7 plan approved its use in retrieval)

## Context
TASKS stage 7 asks to "handle department renames between years". The map
(`evals/municipal/departments.yaml`, 19 entries) is confirmed. The stage-7 plan
said retrieval should find a department under either year's name. The plan's
suggested mechanism was a tag in chunk metadata and context headers.

## Options
1. Chunk-side: add the other names to budget chunks' context headers.
   - Pros: found by any query.
   - Cons: re-embeds the budget chunks, and the index changes whether the toggle is on or off.
2. Query-side: when the question names a department, also search the question with each
   of that department's other names.
   - Pros: no re-embedding; off means exactly today's behaviour.

## Decision
Option 2, as a config toggle `retrieval.department_aliases` (default off). It applies
only to municipalities matched by code. It swaps the first (longest) department name
found and adds up to 3 variant queries. Both the verified pipeline and the agent's
`search_filings` use it.

The locked municipal set has no rename questions, and adding some would reopen it, so
the technique is measured with a separate check. `evals/renames.py` builds 55 probes
from the confirmed map, in both directions, and runs them retrieval-only through
`facts_verifier_final_municipal`. Results are in `evals/municipal/RENAMES.md`:

| Toggle | Name hit@5 | Map-page hit@5 |
| --- | --- | --- |
| off | 0.818 | 0.255 |
| on | 0.855 | 0.291 |

The cost was $0.0001.

## Consequences
- **Gain:** small. Clear wins are Building, Halton Court, Transportation Planning and
  Economic Development/Tourism. Burlington's Engineering Services and Finance probes got
  worse: the extra queries pull in capital project sheets that do not name the department.
- **Default:** the toggle stays off, and no table row changes. Turning it on by default
  would need a re-run of the municipal rows.
- **Revisit:** a chunk-side version, or ranking budget operating pages higher, if rename
  questions are added to a future eval set.
