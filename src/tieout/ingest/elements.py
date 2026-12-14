"""Docling document → flat list of Elements in reading order.

Everything downstream (clean, structure, tables, chunking) works on Elements, so it can
be unit-tested without Docling. Page numbers are 0-based (FinanceBench convention);
boxes are PDF points with a top-left origin (ADR 0015).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Box:
    page_no: int
    l: float  # noqa: E741
    t: float
    r: float
    b: float

    def as_dict(self) -> dict[str, Any]:
        return {"page_no": self.page_no, "l": self.l, "t": self.t, "r": self.r, "b": self.b}


@dataclass(frozen=True)
class Cell:
    text: str
    header: bool = False  # column header
    row_header: bool = False


@dataclass
class Element:
    kind: str  # heading | text | list_item | table | caption | furniture | toc | picture | other
    text: str
    page_no: int
    boxes: list[Box] = field(default_factory=list)
    grid: list[list[Cell]] | None = None  # tables only
    caption: str | None = None  # tables only, from Docling captions
    label: str = ""  # original Docling label


_KIND = {
    "section_header": "heading",
    "title": "heading",
    "text": "text",
    "paragraph": "text",
    "list_item": "list_item",
    "caption": "caption",
    "footnote": "text",
    "page_header": "furniture",
    "page_footer": "furniture",
    "table": "table",
    "document_index": "toc",
    "picture": "picture",
    "chart": "picture",
}


def from_docling(doc: Any) -> list[Element]:
    from docling_core.types.doc import ContentLayer, CoordOrigin, TableItem

    out: list[Element] = []
    for item, _lvl in doc.iterate_items(included_content_layers=set(ContentLayer)):
        if not getattr(item, "prov", None):
            continue
        label = str(getattr(item.label, "value", item.label))
        kind = _KIND.get(label, "other")
        if getattr(item, "content_layer", None) == ContentLayer.FURNITURE:
            kind = "furniture"
        boxes = []
        for p in item.prov:
            h = doc.pages[p.page_no].size.height
            bb = p.bbox
            if bb.coord_origin == CoordOrigin.BOTTOMLEFT:
                bb = bb.to_top_left_origin(page_height=h)
            boxes.append(
                Box(p.page_no - 1, round(bb.l, 2), round(bb.t, 2), round(bb.r, 2), round(bb.b, 2))
            )
        grid = None
        caption = None
        text = getattr(item, "text", "") or ""
        if isinstance(item, TableItem):
            grid = [
                [Cell(c.text or "", bool(c.column_header), bool(c.row_header)) for c in row]
                for row in item.data.grid
            ]
            caption = item.caption_text(doc) or None
        out.append(Element(kind, text, boxes[0].page_no, boxes, grid, caption, label))
    return out
