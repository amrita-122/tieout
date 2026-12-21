# ADR 0060: Stage-7 municipalities

- **Status:** accepted
- **Date:** 2026-12-20
- **Decided by:** user (stage-7 planning)

## Context
BRIEF › Data sources: "Pick 3–5 municipalities (e.g. Niagara/Halton area)". TASKS stage 7: "The user approves the list."

## Options
1. Four Halton/Niagara lower-tier cities: Burlington, Oakville, St. Catharines, Niagara Falls. Similar FIR structure, moderate budget-book size.
2. Three mixed tiers: Hamilton, Halton Region, Burlington. More variety; 1,000+ page budget books.
3. Option 1 plus Niagara Region (five).

## Decision
Option 1: City of Burlington, Town of Oakville, City of St. Catharines, City of Niagara Falls.

## Consequences
- Four `entities` rows with `entity_type='municipality'`, on the watchlist.
- All four are lower-tier, so upper/single-tier transfer is not measured; note this in the results.
