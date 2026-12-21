"""Metadata pre-filters from the question (rule-based; no LLM).

- entity: watchlist names matched after normalization ("Coca Cola" = "Coca-Cola"),
  plus a small hand-maintained alias list ("JnJ"). Names that are common words
  ("Block") only match with their capitalization.
- fiscal years: "FY2018", "FY 2018", "FY18", "2018". A document passes when its fiscal
  year is any year the question mentions (multi-year questions keep all years).

The filters are applied in SQL before ranking (dense.apply_filters). If a filtered
search returns nothing, the caller relaxes years first, then the entity.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from tieout.retrieval.dense import Filters

ALIASES: dict[str, tuple[str, ...]] = {
    "Johnson & Johnson": ("JnJ", "J&J", "J and J"),
    "JPMorgan": ("JP Morgan", "J.P. Morgan", "JPMorgan Chase", "JPM"),
    "MGM Resorts": ("MGM",),
    "Coca-Cola": ("Coke",),
    "AMD": ("Advanced Micro Devices",),
    "Block": ("Square",),
    "3M": ("Minnesota Mining",),
    # stage 7 municipalities (ADR 0060): the bare place name
    "City of Burlington": ("Burlington",),
    "Town of Oakville": ("Oakville",),
    "City of St. Catharines": ("St. Catharines", "St Catharines", "Saint Catharines"),
    "City of Niagara Falls": ("Niagara Falls",),
}
CASE_SENSITIVE = {"Block", "Square", "Coke"}
_SUFFIX = re.compile(r"\b(?:corporation|corp|incorporated|inc|company|co|plc|ltd|the)\b")


def _norm(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return f" {re.sub(r'\s+', ' ', s).strip()} "


def _variants(name: str) -> set[str]:
    out = {name, *ALIASES.get(name, ())}
    stripped = _SUFFIX.sub(" ", name.lower()).strip()
    if stripped and stripped != name.lower():
        out.add(stripped)
    return out


def match_entities(question: str, entities: Iterable[tuple[int, str]]) -> tuple[int, ...]:
    qn = _norm(question)
    hits = []
    for eid, name in entities:
        for v in _variants(name):
            if v in CASE_SENSITIVE or name in CASE_SENSITIVE:
                if re.search(rf"\b{re.escape(v)}\b", question):
                    hits.append(eid)
                    break
            elif _norm(v) in qn:
                hits.append(eid)
                break
    return tuple(sorted(set(hits)))


_YEAR = re.compile(r"\bFY\s?((?:19|20)\d{2}|\d{2})\b|\b((?:19|20)\d{2})\b", re.IGNORECASE)


def match_years(question: str) -> tuple[int, ...]:
    ys = set()
    for m in _YEAR.finditer(question):
        y = m.group(1) or m.group(2)
        ys.add(int(y) + 2000 if len(y) == 2 else int(y))
    return tuple(sorted(ys))


def extract(question: str, entities: Iterable[tuple[int, str]]) -> Filters:
    return Filters(entity_ids=match_entities(question, entities), years=match_years(question))


def relaxations(f: Filters) -> list[Filters]:
    """Filters to try in order: as extracted, without years, without anything."""
    out = [f]
    if f.years:
        out.append(Filters(entity_ids=f.entity_ids))
    if f.entity_ids:
        out.append(Filters())
    return out
