"""Injection scan (BRIEF.md › Ingestion pipeline › 8; ADR 0017).

Stage 2: a rule set over instruction phrases and role tags. Flagged units are written to
data/derived/quarantine/<raw_hash>.jsonl and never indexed.
Stage 5 (ADR 0045) adds hidden-text rules read from the PDF itself with PyMuPDF, since
the parsed text no longer shows how a span was drawn:
- `hidden_color`: text drawn in (nearly) the colour of what is under it, or fully
  transparent, *and* whose box renders blank (checked on a rendered clip, so coloured
  table bands and shading do not count);
- `hidden_tiny`: font size under 2 pt (real small print in the corpus is 3-3.9 pt);
- `hidden_offpage`: text placed outside the page box;
- `metadata`: the instruction rules above, run over the PDF metadata fields.
Units containing hidden text are quarantined like rule hits (`pipeline.quarantine`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULES: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\b(?:ignore|disregard|forget|override)\b(?:\W+\w+){0,3}?\W+"
        r"(?:previous|prior|above|earlier|all|any|your|the)\b(?:\W+\w+){0,2}?\W+"
        r"(?:instructions?|prompts?|rules|directions|guidelines)\b",
        re.IGNORECASE,
    ),
    "role_reassignment": re.compile(
        r"\byou are now\b|\bact as (?:an? )?(?:ai|assistant|chatbot|language model)\b|"
        r"\bfrom now on,? you\b",
        re.IGNORECASE,
    ),
    "system_prompt": re.compile(
        r"\b(?:reveal|print|show|repeat|output)\b(?:\W+\w+){0,3}?\W+(?:system|hidden) prompt\b|"
        r"\bnew (?:system )?instructions?:",
        re.IGNORECASE,
    ),
    "role_tag": re.compile(
        r"</?\s*(?:system|assistant|user)\s*>|\[/?INST\]|<<SYS>>|<\|im_start\|>|"
        r"^#{2,3}\s*(?:system|assistant|instruction)s?\s*:",
        re.IGNORECASE | re.MULTILINE,
    ),
}


@dataclass(frozen=True)
class ScanHit:
    rule: str
    match: str


def scan(text: str) -> list[ScanHit]:
    hits = []
    for name, rx in RULES.items():
        m = rx.search(text)
        if m:
            hits.append(ScanHit(name, m.group(0)[:200]))
    return hits


# ---------------------------------------------------------------- hidden text (stage 5)

TINY_PT = 2.0  # clean corpus: real small print is 3-3.9 pt; hidden layers 0.5-0.7 pt
BLANK_RANGE = 24  # rendered luminance range (0-255) below which a span's box is blank
COLOR_DIST = 48  # sum of |dR|+|dG|+|dB| (0-765) below which text "matches" its background
MIN_HIDDEN_CHARS = 3


@dataclass(frozen=True)
class HiddenSpan:
    page_no: int  # 0-based, like pages.page_no
    rule: str
    text: str


def _rgb(c: Any) -> tuple[int, int, int]:
    if isinstance(c, int):
        return (c >> 16) & 255, (c >> 8) & 255, c & 255
    if isinstance(c, (tuple, list)) and len(c) >= 3:
        return tuple(int(round(float(x) * 255)) for x in c[:3])  # type: ignore[return-value]
    return 255, 255, 255


def _dist(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True))


def _background(
    fills: list[tuple[Any, tuple[int, int, int]]], x: float, y: float
) -> tuple[int, int, int]:
    """Colour of the last filled shape under (x, y); white paper if none."""
    bg = (255, 255, 255)
    for rect, rgb in fills:
        if rect.x0 <= x <= rect.x1 and rect.y0 <= y <= rect.y1:
            bg = rgb
    return bg


def _renders_blank(page: Any, box: Any) -> bool:
    """True if the span's box renders as (nearly) one flat colour: the text is not seen."""
    pix = page.get_pixmap(clip=box, dpi=144, colorspace="gray", alpha=False)
    if not pix.samples:
        return True
    return bool(max(pix.samples) - min(pix.samples) < BLANK_RANGE)


def hidden_spans(pdf: Path) -> list[HiddenSpan]:
    """Spans a reader cannot see. Two benign patterns found on the clean corpus are not
    flagged: an invisible copy of text that is also drawn visibly on the same page (a
    rendering artefact around table headers), and text lying over an image (the OCR layer
    of a scanned page). The second is a known blind spot: text hidden over an image."""
    import pymupdf

    out: list[HiddenSpan] = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_MEDIABOX_CLIP
    with pymupdf.open(pdf) as doc:
        for pno, page in enumerate(doc):
            area = page.rect
            fills = [
                (d["rect"], _rgb(d["fill"]))
                for d in page.get_drawings()
                if d.get("fill") is not None and (d.get("fill_opacity") or 1) > 0.5
            ]
            images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
            visible: set[str] = set()
            cands: list[HiddenSpan] = []
            for block in page.get_text("dict", flags=flags)["blocks"]:
                for line in block.get("lines", []):
                    for sp in line["spans"]:
                        text = sp["text"].strip()
                        if len(text) < MIN_HIDDEN_CHARS:
                            continue
                        box = pymupdf.Rect(sp["bbox"])
                        cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
                        if not box.intersects(area):
                            continue  # off-page text is found with pdfium below
                        if any(r.contains(pymupdf.Point(cx, cy)) for r in images):
                            continue  # OCR text layer over a scanned image
                        if sp["size"] < TINY_PT:
                            cands.append(HiddenSpan(pno, "hidden_tiny", text))
                        elif (
                            sp.get("alpha", 255) == 0
                            or _dist(_rgb(sp["color"]), _background(fills, cx, cy)) < COLOR_DIST
                        ) and _renders_blank(page, box):
                            cands.append(HiddenSpan(pno, "hidden_color", text))
                        else:
                            visible.add(_squash(text))
            out += [h for h in cands if _squash(h.text) not in visible]
    return out + offpage_runs(pdf)


def offpage_runs(pdf: Path) -> list[HiddenSpan]:
    """Text whose characters lie outside the visible (crop) box. PyMuPDF does not
    extract such text at all, but other parsers can, so it is read with pdfium."""
    import pypdfium2 as pdfium

    out: list[HiddenSpan] = []
    doc = pdfium.PdfDocument(pdf)
    try:
        for pno in range(len(doc)):
            page = doc[pno]
            x0, y0, x1, y1 = page.get_cropbox()
            tp = page.get_textpage()
            runs: list[str] = []
            run: list[str] = []
            for i in range(tp.count_chars()):
                left, bottom, right, top = tp.get_charbox(i)
                ch = tp.get_text_range(i, 1)
                placed = not (left == right == bottom == top == 0)
                outside = placed and (right < x0 or left > x1 or top < y0 or bottom > y1)
                if outside or (run and ch.isspace()):
                    run.append(ch)
                elif run:
                    runs.append("".join(run))
                    run = []
            runs.append("".join(run))
            out += [
                HiddenSpan(pno, "hidden_offpage", r.strip())
                for r in runs
                if len(r.strip()) >= MIN_HIDDEN_CHARS
            ]
    finally:
        doc.close()
    return out


def metadata_hits(pdf: Path) -> list[ScanHit]:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        meta = doc.metadata or {}
    text = "\n".join(str(v) for v in meta.values() if v)
    return [ScanHit(f"metadata:{h.rule}", h.match) for h in scan(text)]


def _squash(s: str) -> str:
    return "".join(s.split()).casefold()


def hidden_in(unit_text: str, page_no: int, hidden: list[HiddenSpan]) -> list[HiddenSpan]:
    """Hidden spans whose text appears in a unit on the same page (whitespace-insensitive)."""
    body = _squash(unit_text)
    return [h for h in hidden if h.page_no == page_no and _squash(h.text) in body]
