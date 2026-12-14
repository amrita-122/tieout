"""Tables as units (BRIEF.md › Ingestion pipeline › 6).

A table is kept whole when it fits the token budget; otherwise it is split by row
groups and every part repeats the column headers (and the current group label, e.g.
"Current assets:"). Caption, units/scale and period columns go to chunk metadata
(ADR 0018). Numbers in body cells are normalized ("(1,234)" → "-1234").
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from tieout.ingest.clean import Scale, detect_scale, normalize_number_text, parse_number
from tieout.ingest.elements import Cell, Element

_PERIOD = re.compile(
    r"\b(?:19|20)\d{2}\b|\bQ[1-4]\b|quarter|months? ended|weeks? ended|year ended|fiscal|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d",
    re.IGNORECASE,
)
_CURRENCY_ONLY = re.compile(r"^[$€£¥]$")


@dataclass
class Table:
    columns: list[str]  # one combined header label per column ("" for the row-label column)
    rows: list[list[str]]  # body rows, numbers normalized
    caption: str | None
    scale: Scale | None
    period_columns: list[str]
    header_found: bool
    continued_from: int | None = None  # table_id of the table this continues
    scale_source: str | None = None  # "table" (stated with the table) | "section" (inherited)
    table_id: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def meta(self) -> dict[str, Any]:
        return {
            "table_id": self.table_id,
            "caption": self.caption,
            "units": self.scale.units if self.scale else None,
            "scale": self.scale.factor if self.scale else None,
            "scale_phrase": self.scale.phrase if self.scale else None,
            "scale_source": (self.scale_source or "table") if self.scale else None,
            "period_columns": self.period_columns,
            "columns": self.columns,
            "n_rows": len(self.rows),
            "continued_from": self.continued_from,
        }


def _is_numberish(t: str) -> bool:
    return parse_number(t) is not None


def _header_rows(grid: list[list[Cell]]) -> int:
    n = 0
    for row in grid:
        if any(c.header for c in row):
            n += 1
        else:
            break
    if n:
        return n
    # No Docling header flags: treat a non-numeric first row as the header when the
    # rows below carry numbers.
    if len(grid) > 2:
        first_texty = all(not _is_numberish(c.text) for c in grid[0] if c.text)
        below_numeric = any(_is_numberish(c.text) for row in grid[1:] for c in row[1:])
        nonempty = sum(1 for c in grid[0][1:] if c.text)
        if first_texty and below_numeric and nonempty >= 1:
            return 1
    return 0


def build_table(e: Element, context: list[str], table_id: int = 0) -> Table:
    """`context` is the text of up to a few elements just before the table (for caption
    and scale)."""
    grid = [list(r) for r in (e.grid or []) if r]
    if not grid:
        return Table([], [], e.caption, None, [], False, table_id=table_id)
    n_cols = max(len(r) for r in grid)
    grid = [r + [Cell("")] * (n_cols - len(r)) for r in grid]
    nh = _header_rows(grid)
    header, body = grid[:nh], grid[nh:]

    # The top-left header cell often holds the scale phrase: keep it as metadata.
    corner = header[0][0].text if header else ""
    scale = detect_scale(
        corner, e.caption, *reversed(context), *(c.text for r in header for c in r)
    )
    columns = []
    for j in range(n_cols):
        parts: list[str] = []
        for r in header:
            t = r[j].text.strip()
            if t and t not in parts and not _is_scale_note(t):  # scale goes to meta
                parts.append(t)
        columns.append(" ".join(parts))

    rows = []
    for r in body:
        cells = [r[0].text.strip()] + [
            "" if _CURRENCY_ONLY.match(c.text.strip()) else normalize_number_text(c.text)
            for c in r[1:]
        ]
        filled = {c for c in cells if c}
        if cells[0] and filled == {cells[0]}:  # spanning label repeated across columns
            cells = [cells[0]] + [""] * (n_cols - 1)
        rows.append(cells)

    # Drop columns that are empty everywhere (grid artifacts, currency-sign columns).
    keep = [j for j in range(n_cols) if columns[j] or any(row[j] for row in rows)]
    columns = [columns[j] for j in keep]
    rows = [[row[j] for j in keep] for row in rows if any(row)]

    caption = e.caption or _caption_from_context(context)
    periods = [c for c in columns[1:] if c and _PERIOD.search(c)]
    return Table(columns, rows, caption, scale, periods, bool(nh), table_id=table_id)


_SCALE_NOTE = re.compile(
    r"^\(?\s*(?:\$|dollars|amounts|u\.?s\.? dollars)?\s*(?:are\s+)?in\s+(?:u\.?s\.?\s+)?"
    r"(?:dollars\s+)?(?:thousands|millions|billions)\b|"
    r"^\(\s*(?:us|u\.s\.|c)?\$\s*(?:thousand|million|billion)s?\s*\)$",
    re.IGNORECASE,
)


def _is_scale_note(t: str) -> bool:
    """A cell that only states the scale, e.g. "(in millions, except per share data)"."""
    return bool(_SCALE_NOTE.match(t.strip()))


def _caption_from_context(context: list[str]) -> str | None:
    for t in reversed(context):
        t = t.strip()
        if t and len(t) <= 200 and not detect_scale(t):
            return t
    return None


def link_continuations(tables: list[tuple[Element, Table]]) -> None:
    """A headerless table at the top of the next page with the same column count as the
    previous table continues it: inherit columns, caption, scale and periods."""
    for (pe, prev), (e, t) in zip(tables, tables[1:], strict=False):
        if (
            not t.header_found
            and e.page_no == pe.page_no + 1
            and len(t.columns) == len(prev.columns)
            and any(prev.columns)
        ):
            t.columns = list(prev.columns)
            t.caption = t.caption or prev.caption
            if prev.scale is not None and (t.scale is None or t.scale_source == "section"):
                t.scale, t.scale_source = prev.scale, prev.scale_source
            t.period_columns = list(prev.period_columns)
            t.continued_from = prev.continued_from or prev.table_id
            t.header_found = True


def _md_row(cells: list[str]) -> str:
    return "| " + " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells) + " |"


def render(t: Table, rows: list[list[str]]) -> str:
    lines = []
    if any(t.columns):
        lines.append(_md_row(t.columns))
        lines.append(_md_row(["---"] * len(t.columns)))
    lines.extend(_md_row(r) for r in rows)
    return "\n".join(lines)


def _is_label(row: list[str]) -> bool:
    return bool(row[0]) and not any(row[1:])


@dataclass(frozen=True)
class TablePart:
    text: str
    row_start: int  # body-row index, inclusive
    row_end: int  # exclusive
    part: int
    n_parts: int
    carried_label: str | None


def split_table(t: Table, max_tokens: int, count: Callable[[str], int]) -> list[TablePart]:
    """Split by row groups so each part fits `max_tokens` (a single oversized row is
    emitted on its own). Every part repeats the column headers; a part that starts
    inside a group repeats that group's label row."""
    if not t.rows:
        return [TablePart(render(t, []), 0, 0, 1, 1, None)] if any(t.columns) else []
    base = count(render(t, []))
    spans: list[tuple[int, int, str | None]] = []
    start, used, label = 0, base, None
    current_label: list[str] | None = None
    for i, row in enumerate(t.rows):
        cost = count(_md_row(row)) + 1
        if i > start and used + cost > max_tokens:
            spans.append((start, i, label))
            start = i
            label = None if _is_label(row) else (current_label[0] if current_label else None)
            used = base + (count(_md_row(current_label)) + 1 if label and current_label else 0)
        used += cost
        if _is_label(row):
            current_label = row
    spans.append((start, len(t.rows), label))
    parts = []
    for k, (a, b, lab) in enumerate(spans, 1):
        rows = t.rows[a:b]
        if lab:
            rows = [[lab] + [""] * (len(t.columns) - 1)] + rows
        parts.append(TablePart(render(t, rows), a, b, k, len(spans), lab))
    return parts
