"""Local labelling page for the eval sheets: the stage-4 change sheets (ADRs 0010, 0035)
and the stage-7 municipal narrative questions (ADR 0063: Claude drafts, the user reviews).

Off unless LABEL_UI=true. It is mounted only in a local `uvicorn` run, never in the
Docker or deployed app, because it writes files in the repo. It reads and writes the
same CSVs a spreadsheet would. Only the label columns can change, and only to values
the scorer accepts. Nothing from the detector's output is served, so it can't bias the
labels.
"""

from __future__ import annotations

import csv
import io
import os
import re
import threading
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from tieout.config import EVALS_DIR
from tieout.db import DocumentRow, PageRow

Sheet = Literal["numeric", "risk", "narrative"]
SHEETS: dict[str, Path] = {
    "numeric": EVALS_DIR / "changes" / "numeric_sheet.csv",
    "risk": EVALS_DIR / "changes" / "risk_sheet.csv",
    "narrative": EVALS_DIR / "municipal" / "narrative_sheet.csv",
}
EDITABLE: dict[str, tuple[str, ...]] = {
    "numeric": ("check_new_current", "check_new_prior", "check_old_current", "note"),
    "risk": ("gold_partner", "gold_change"),
    "narrative": ("decision", "question_final", "answer_final", "page_final", "note"),
}
DECISIONS = ("approve", "edit", "reject")
_PARTNER = re.compile(r"^(ok|none|old:\d+|new:\d+)$")
_lock = threading.Lock()

router = APIRouter(prefix="/label", tags=["labels"])


def _read(sheet: str) -> tuple[list[str], list[dict[str, str]]]:
    with SHEETS[sheet].open(newline="") as f:
        r = csv.DictReader(f)
        return list(r.fieldnames or []), list(r)


def _write(sheet: str, cols: list[str], rows: list[dict[str, str]]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path = SHEETS[sheet]
    tmp = path.with_suffix(".csv.tmp")
    tmp.write_text(buf.getvalue())
    os.replace(tmp, path)  # atomic: a crash never leaves a half-written sheet


def valid(sheet: str, field: str, value: str) -> str:
    """The cleaned value, or ValueError. Mirrors evals/change_score.py's parsing."""
    v = value.strip()
    if field not in EDITABLE[sheet]:
        raise ValueError(f"{field} is not a label column")
    if v == "" or field == "note":
        if len(v) > 500:
            raise ValueError("note longer than 500 characters")
        return v
    if sheet == "narrative":
        if field == "decision":
            if v.lower() not in DECISIONS:
                raise ValueError("use approve, edit or reject")
            return v.lower()
        if field == "page_final":
            if not v.isdigit() or int(v) < 1:
                raise ValueError("a PDF page number (1-based)")
            return v
        if len(v) > 1500:
            raise ValueError("longer than 1500 characters")
        return v
    if sheet == "numeric":
        if v.lower() in ("ok", "na"):
            return v.lower()
        try:
            Decimal(v.replace(",", "").replace("$", ""))
        except InvalidOperation as e:
            raise ValueError("use ok, na or a number at the row's scale") from e
        return v
    if field == "gold_partner":
        if not _PARTNER.match(v.lower()):
            raise ValueError("use ok, none, old:<idx> or new:<idx>")
        return v.lower()
    if v.lower() not in ("unchanged", "minor", "material"):
        raise ValueError("use unchanged, minor or material")
    return v.lower()


def done(sheet: str, row: dict[str, str]) -> bool:
    if sheet == "narrative":
        d = row["decision"].strip()
        if d == "edit":  # an edit needs at least one changed field
            return any(row[c].strip() for c in ("question_final", "answer_final", "page_final"))
        return d in ("approve", "reject")
    if sheet == "numeric":
        return all(row[c].strip() for c in EDITABLE["numeric"][:3])
    g = row["gold_partner"].strip()
    if not g:
        return False
    paired = g.startswith(("old:", "new:")) or (
        g == "ok" and row["old_idx"].strip() and row["new_idx"].strip()
    )
    return bool(row["gold_change"].strip()) if paired else True


@router.get("/{sheet}")
def read_sheet(sheet: Sheet) -> dict[str, Any]:
    cols, rows = _read(sheet)
    return {
        "columns": cols,
        "editable": list(EDITABLE[sheet]),
        "rows": [r | {"_i": str(i), "_done": str(done(sheet, r))} for i, r in enumerate(rows)],
    }


class LabelIn(BaseModel):
    values: dict[str, str]


@router.put("/{sheet}/{i}")
def write_label(sheet: Sheet, i: int, body: LabelIn) -> dict[str, Any]:
    with _lock:
        cols, rows = _read(sheet)
        if not 0 <= i < len(rows):
            raise HTTPException(404, "no such row")
        try:
            clean = {k: valid(sheet, k, v) for k, v in body.values.items()}
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        rows[i].update(clean)
        _write(sheet, cols, rows)
        return rows[i] | {"_i": str(i), "_done": str(done(sheet, rows[i]))}


def page_lookup(s: Any, title: str, pdf_page: int) -> dict[str, Any]:
    """Sheet pages are 1-based (what a PDF viewer shows); pages.page_no is 0-based."""
    pid = s.scalar(
        select(PageRow.id)
        .join(DocumentRow, DocumentRow.id == PageRow.document_id)
        .where(
            DocumentRow.title == title,
            DocumentRow.acl_scope == "public",
            PageRow.page_no == pdf_page - 1,
        )
    )
    if pid is None:
        raise HTTPException(404, "page not found")
    return {"page_id": pid, "image_url": f"/pages/{pid}/image"}
