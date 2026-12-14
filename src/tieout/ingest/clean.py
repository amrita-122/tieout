"""Clean step (BRIEF.md › Ingestion pipeline › 3).

- page furniture: Docling's furniture layer, page-number lines, and short lines repeated
  on most pages;
- HTML junk for web sources (nav, cookie banners);
- unicode/ligatures (NFKC), invisible characters, whitespace, hyphenated line breaks;
- number normalization: "(1,234)" → "-1234"; scale words ("in millions") captured as
  metadata, never lost;
- TOC / index pages flagged so they are not chunked (the page row itself stays, so page
  numbers remain intact).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from tieout.ingest.elements import Element

# ---------------------------------------------------------------- text normalization

_INVISIBLE = dict.fromkeys(map(ord, "­​‌‍⁠﻿"), None)
_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "−": "-"})


def normalize_text(s: str) -> str:
    """NFKC (ligatures ﬁ→fi, full-width forms), drop invisible chars, rejoin
    hyphenated line breaks, collapse whitespace."""
    s = unicodedata.normalize("NFKC", s).translate(_INVISIBLE).translate(_DASHES)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)  # "finan-\ncial" → "financial"
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    return s.strip()


# ---------------------------------------------------------------- numbers and scale

_NUM = re.compile(
    r"""^\s*
    (?P<neg1>-|–|—)?\s*
    (?P<open>\()?\s*
    (?P<cur>[$€£¥]|US\$|C\$)?\s*
    (?P<neg2>-)?\s*
    (?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    \s*(?P<pct>%)?\s*
    (?P<close>\))?\s*
    (?P<cur2>[$€£¥])?\s*$""",
    re.VERBOSE,
)


@dataclass(frozen=True)
class Number:
    value: Decimal
    percent: bool
    currency: str | None


def parse_number(s: str) -> Number | None:
    """Parse a financial-table number. "(1,234)" → -1234; "$ 837 $" → 837 (Docling
    sometimes leaks the next column's currency sign); "(4.8%)" → -4.8 percent."""
    m = _NUM.match(s)
    if not m:
        return None
    if bool(m["open"]) != bool(m["close"]):
        return None
    try:
        v = Decimal(m["num"].replace(",", ""))
    except InvalidOperation:  # pragma: no cover - regex guarantees digits
        return None
    if m["open"] or m["neg2"] or (m["neg1"] == "-"):
        v = -v
    cur = m["cur"] or m["cur2"]
    return Number(v, bool(m["pct"]), "USD" if cur in ("$", "US$") else cur)


def normalize_number_text(s: str) -> str:
    """Cell text with its number normalized; non-numeric text is returned unchanged."""
    n = parse_number(s)
    if n is None:
        return s.strip()
    txt = format(n.value, "f")
    return txt + "%" if n.percent else txt


_SCALE_WORDS = {"thousand": 10**3, "million": 10**6, "billion": 10**9}
_SCALE = re.compile(
    r"\b(?:in|dollars in|amounts in|\$ in|\$\s*in)\s+(?:u\.?s\.?\s+)?(?:dollars\s+)?"
    r"(?:\w+\s+)?(thousand|million|billion)s?\b|"
    r"\(\s*(?:(?:us|u\.s\.|c)?\$\s*)?(thousand|million|billion)s?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Scale:
    factor: int
    phrase: str  # the source text it was read from, kept verbatim
    units: str | None  # "USD" when the phrase names dollars


def detect_scale(*texts: str | None) -> Scale | None:
    """First scale phrase in `texts`, e.g. "(Dollars in millions, except per share data)"."""
    for t in texts:
        if not t:
            continue
        m = _SCALE.search(t)
        if m:
            word = (m.group(1) or m.group(2)).lower()
            units = "USD" if re.search(r"\$|dollar", t, re.IGNORECASE) else None
            return Scale(_SCALE_WORDS[word], t.strip()[:200], units)
    return None


# ---------------------------------------------------------------- furniture

_PAGE_NO = re.compile(
    r"^(?:page\s+)?[-–—]?\s*(?:[A-Z]-)?\d{1,4}\s*[-–—]?(?:\s+of\s+\d+)?$|^[ivxlc]{1,6}$",
    re.IGNORECASE,
)
_TOC_LINK = re.compile(r"^(?:back to )?(?:table of contents|index)$", re.IGNORECASE)


def _shape(text: str) -> str:
    """Line shape for repetition counting: case/digits/space-insensitive."""
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.lower())).strip()


def furniture_shapes(
    elements: list[Element], n_pages: int, min_frac: float = 0.4, max_len: int = 80
) -> set[str]:
    """Short non-table lines that repeat on at least `min_frac` of pages (min 3 pages)."""
    pages_by_shape: dict[str, set[int]] = {}
    for e in elements:
        if e.kind in ("table", "toc", "picture") or not e.text or len(e.text) > max_len:
            continue
        pages_by_shape.setdefault(_shape(e.text), set()).add(e.page_no)
    need = max(3, int(n_pages * min_frac))
    return {s for s, pages in pages_by_shape.items() if len(pages) >= need}


def is_furniture(e: Element, shapes: set[str]) -> bool:
    if e.kind == "furniture":
        return True
    if e.kind in ("table", "toc", "picture"):
        return False
    t = e.text.strip()
    if detect_scale(t):  # "(in millions)" may repeat on many pages; it is data, not furniture
        return False
    return bool(_PAGE_NO.match(t) or _TOC_LINK.match(t) or _shape(t) in shapes)


# ---------------------------------------------------------------- web junk

_WEB_JUNK = re.compile(
    r"(we use cookies|cookie (?:policy|settings|preferences)|accept (?:all )?cookies|"
    r"skip to (?:main )?content|^(?:home|menu|search|sign in|log in|subscribe)$|"
    r"all rights reserved|privacy policy|terms of use)",
    re.IGNORECASE,
)


def is_web_junk(e: Element) -> bool:
    """Nav/menu/cookie/footer lines in web sources (only applied to HTML-derived docs)."""
    return e.kind != "table" and len(e.text) < 200 and bool(_WEB_JUNK.search(e.text))


# ---------------------------------------------------------------- TOC / index pages

_TOC_HEADING = re.compile(
    r"^(?:table of contents|contents|index|index to (?:financial statements|exhibits)|"
    r"exhibit index)$",
    re.IGNORECASE,
)


def toc_pages(elements: list[Element]) -> set[int]:
    """Pages that are mostly a table of contents or an index.

    A page counts when it has a Docling document_index element or a TOC/index heading,
    and that TOC material is most of the page's text (so a real section that merely
    starts with an "Index to Financial Statements" box is kept).
    """
    by_page: dict[int, list[Element]] = {}
    for e in elements:
        if e.kind not in ("furniture", "picture"):
            by_page.setdefault(e.page_no, []).append(e)
    out = set()
    for p, els in by_page.items():
        marker = any(e.kind == "toc" for e in els) or any(
            e.kind == "heading" and _TOC_HEADING.match(e.text.strip()) for e in els
        )
        if not marker:
            continue
        toc_chars = sum(_len(e) for e in els if e.kind == "toc")
        body_chars = sum(_len(e) for e in els if e.kind in ("text", "list_item", "table"))
        lines_with_refs = sum(
            1
            for e in els
            if e.kind in ("text", "list_item")
            and re.search(r"(?:\.{3,}|\s)\d{1,3}$", e.text.strip())
        )
        n_text = sum(1 for e in els if e.kind in ("text", "list_item")) or 1
        if toc_chars >= body_chars or lines_with_refs / n_text >= 0.5:
            out.add(p)
    return out


def _len(e: Element) -> int:
    if e.grid is not None:
        return sum(len(c.text) for row in e.grid for c in row)
    return len(e.text)


# ---------------------------------------------------------------- apply


@dataclass
class CleanResult:
    elements: list[Element]  # cleaned, furniture/junk removed, reading order kept
    toc_pages: set[int]
    removed: Counter[str]


def clean(elements: list[Element], n_pages: int, *, web: bool = False) -> CleanResult:
    shapes = furniture_shapes(elements, n_pages)
    tocs = toc_pages(elements)
    removed: Counter[str] = Counter()
    out = []
    for e in elements:
        if is_furniture(e, shapes):
            removed["furniture"] += 1
            continue
        if web and is_web_junk(e):
            removed["web_junk"] += 1
            continue
        if e.kind == "picture" and not e.text:
            removed["picture"] += 1
            continue
        e.text = normalize_text(e.text)
        if e.caption:
            e.caption = normalize_text(e.caption)
        if e.grid is not None:
            e.grid = [
                [type(c)(normalize_text(c.text), c.header, c.row_header) for c in row]
                for row in e.grid
            ]
        if not e.text and e.grid is None:
            removed["empty"] += 1
            continue
        out.append(e)
    return CleanResult(out, tocs, removed)
