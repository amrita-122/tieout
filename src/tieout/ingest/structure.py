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
    t = re.sub(r"\s+", " ", text).strip()
    t = re.sub(r"\s*\((?:amounts|dollars|\$)[^()]*\)$", "", t, flags=re.IGNORECASE)
    return t.rstrip(".:")


def item_scope(path: str) -> str:
    """The Part > Item prefix of a section path (scope of a section-level scale note)."""
    parts = path.split(SEP)
    for i, p in enumerate(parts):
        if heading_level(p) == 2:
            return SEP.join(parts[: i + 1])
    return parts[0] if parts else ""


_ITEM_LINE = re.compile(r"^item\s+\d{1,2}[a-c]?\s*[.\-\u2013\u2014:]", re.IGNORECASE)
_ENDS_WITH_PAGE = re.compile(r"\s\d{1,3}$")
_SCALE_NOTE = re.compile(
    r"^\(\s*(?:amounts|dollars|\$)?[^()]*\bin\s+(?:thousands|millions|billions)\b"
)


def is_heading(e: Element) -> bool:
    """Docling headings, minus scale notes such as "(amounts in millions)"; plus short
    text lines that are SEC Item headings Docling labelled as text (TOC lines that end
    in a page number are not)."""
    t = e.text.strip()
    if len(t) > MAX_HEADING_CHARS * 2:
        return False
    if e.kind == "heading":
        return len(t) <= MAX_HEADING_CHARS and not _SCALE_NOTE.match(t)
    if e.kind == "text":
        return bool(_ITEM_LINE.match(t)) and not _ENDS_WITH_PAGE.search(t)
    return False


def section_paths(elements: list[Element]) -> list[str]:
    """Section path for each element (a heading's own path includes itself)."""
    stack: list[tuple[int, str]] = []
    out = []
    for e in elements:
        if is_heading(e):
            lvl = heading_level(e.text)
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            stack.append((lvl, _title(e.text)))
        out.append(SEP.join(t for _, t in stack))
    return out
