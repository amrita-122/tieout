"""Usability check for FinanceBench: which questions can be evaluated honestly.

A question is usable when its PDF(s) open, and every gold evidence page exists and
its text matches the published evidence. The check also settles whether
evidence_page_num is 0- or 1-based by measuring which offset matches best.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path

import pymupdf

from tieout.config import EVALS_DIR
from tieout.evals.financebench import PDF_DIR, Question, load_questions

MATCH_THRESHOLD = 0.6
OUT = EVALS_DIR / "financebench" / "usability.json"

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(s: str) -> list[str]:
    return _WORD.findall(s.lower())


def overlap(evidence: str, page_text: str) -> float:
    """Fraction of evidence tokens (multiset) found on the page."""
    ev = Counter(_tokens(evidence))
    if not ev:
        return 0.0
    pg = Counter(_tokens(page_text))
    hit = sum(min(c, pg[t]) for t, c in ev.items())
    return hit / sum(ev.values())


@cache
def page_texts(doc_name: str, pdf_dir: Path = PDF_DIR) -> tuple[str, ...] | None:
    path = pdf_dir / f"{doc_name}.pdf"
    if not path.exists():
        return None
    try:
        with pymupdf.open(path) as doc:
            return tuple(page.get_text() for page in doc)
    except (pymupdf.FileDataError, RuntimeError):
        return None


@dataclass
class QuestionCheck:
    id: str
    doc_name: str
    question_type: str
    usable: bool
    reasons: list[str] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)


def check_question(q: Question, offset: int) -> QuestionCheck:
    qc = QuestionCheck(q.id, q.doc_name, q.question_type, usable=True)
    if page_texts(q.doc_name) is None:
        qc.usable = False
        qc.reasons.append("pdf_missing_or_unreadable")
    if not q.evidence:
        qc.usable = False
        qc.reasons.append("no_evidence")
    for ev in q.evidence:
        pages = page_texts(ev.doc_name)
        if pages is None:
            qc.usable = False
            qc.reasons.append(f"evidence_pdf_missing:{ev.doc_name}")
            continue
        idx = ev.page + offset
        if not 0 <= idx < len(pages):
            qc.usable = False
            qc.reasons.append(f"page_out_of_range:{ev.page}")
            continue
        ref = ev.full_page or ev.text
        score = overlap(ref, pages[idx])
        qc.scores.append(round(score, 3))
        if score < MATCH_THRESHOLD:
            qc.usable = False
            qc.reasons.append(f"evidence_mismatch:p{ev.page}:{score:.2f}")
    return qc


def best_offset(questions: list[Question]) -> dict[int, float]:
    """Mean evidence/page overlap for candidate offsets (0 → 0-based index)."""
    result = {}
    for off in (-1, 0, 1):
        scores = []
        for q in questions:
            for ev in q.evidence:
                pages = page_texts(ev.doc_name)
                idx = ev.page + off
                if pages and 0 <= idx < len(pages):
                    scores.append(overlap(ev.full_page or ev.text, pages[idx]))
        result[off] = sum(scores) / max(len(scores), 1)
    return result


def run() -> dict[str, object]:
    qs = load_questions()
    offsets = best_offset(qs)
    offset = max(offsets, key=lambda k: offsets[k])
    checks = [check_question(q, offset) for q in qs]
    usable = [c for c in checks if c.usable]
    report: dict[str, object] = {
        "total_questions": len(qs),
        "usable_questions": len(usable),
        "page_offset_used": offset,
        "mean_overlap_by_offset": {str(k): round(v, 3) for k, v in offsets.items()},
        "match_threshold": MATCH_THRESHOLD,
        "usable_by_type": dict(Counter(c.question_type for c in usable)),
        "unusable": [asdict(c) for c in checks if not c.usable],
        "all": {c.id: c.usable for c in checks},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, sort_keys=True))
    return report


if __name__ == "__main__":
    r = run()
    print({k: v for k, v in r.items() if k not in ("unusable", "all")})
    for u in r["unusable"]:  # type: ignore[attr-defined]
        print(" ", u["id"], u["doc_name"], u["reasons"])
