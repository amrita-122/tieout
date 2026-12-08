"""Structure step (BRIEF.md › Ingestion pipeline › 5): section paths from headings.

Docling reports every section header at level 1, so the level comes from SEC filing
conventions: PART → 1, Item → 2, Note → 3, any other heading → 4. A heading pops every
open heading at its level or deeper. Example: "Part II > Item 7. MD&A > Liquidity".
"""

from __future__ import annotations

import re

from tieout.ingest.elements import Element

SEP = " > "
_PART = re.compile(r"^part\s+(?:[ivx]+|\d)\b", re.IGNORECASE)
_ITEM = re.compile(r"^item\s+\d{1,2}[a-c]?\b", re.IGNORECASE)
_NOTE = re.compile(r"^(?:note\s+\d+|\d{1,2}\.\s+[A-Z])", re.IGNORECASE)
MAX_HEADING_CHARS = 150


def heading_level(text: str) -> int:
    t = text.strip()
    if _PART.match(t):
        return 1
    if _ITEM.match(t):
        return 2
    if _NOTE.match(t):
        return 3
    return 4


def _title(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().rstrip(".:")


def section_paths(elements: list[Element]) -> list[str]:
    """Section path for each element (a heading's own path includes itself)."""
    stack: list[tuple[int, str]] = []
    out = []
    for e in elements:
        if e.kind == "heading" and len(e.text) <= MAX_HEADING_CHARS:
            lvl = heading_level(e.text)
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, _title(e.text)))
        out.append(SEP.join(t for _, t in stack))
    return out
