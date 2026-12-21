"""Change-detection eval set (ADRs 0010, 0035).

- Split: the companies with an in-corpus consecutive pair, split 5 dev / 5 test by
  company (the 10-K companies), plus JPMorgan's 10-Q pair assigned by the same seeded
  draw; 2 dev + 2 test 10-K pairs get hand-labelled risk factors. Locked by SHA-256 in
  evals/LOCKED_TEST.md.
- Sheets and the scorer live alongside (numeric_sheet.csv, risk_sheet.csv).
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from tieout.changes.comparable import report_pairs
from tieout.config import EVALS_DIR
from tieout.db import DocumentRow, EntityRow

CHANGES_DIR = EVALS_DIR / "changes"
SPLIT_FILE = CHANGES_DIR / "split.json"
SEED = 20261215
RISK_PAIRS_PER_SPLIT = 2


def pair_id(new_title: str, old_title: str) -> str:
    return f"{new_title}__vs__{old_title}"


def corpus_pairs(s: Session) -> list[dict[str, str]]:
    """[{company, form, pair, new, old}] for every report pair (ADR 0035)."""
    out = []
    for n, o in report_pairs(s):
        new, old = s.get(DocumentRow, n.id), s.get(DocumentRow, o.id)
        ent = s.get(EntityRow, n.entity_id)
        assert new is not None and old is not None and ent is not None
        out.append(
            {
                "company": ent.name,
                "form": n.base_form,
                "pair": pair_id(new.title, old.title),
                "new": new.title,
                "old": old.title,
            }
        )
    return out


def make_split(pairs: list[dict[str, str]], seed: int = SEED) -> dict[str, dict[str, list[str]]]:
    rng = random.Random(seed)
    k_cos = sorted({p["company"] for p in pairs if p["form"] == "10-K"})
    other = sorted({p["company"] for p in pairs} - set(k_cos))
    rng.shuffle(k_cos)
    half = len(k_cos) // 2
    dev_cos, test_cos = set(k_cos[:half]), set(k_cos[half:])
    for c in other:  # JPMorgan's 10-Q pair: same draw
        (dev_cos if rng.random() < 0.5 else test_cos).add(c)
    out: dict[str, dict[str, list[str]]] = {}
    for name, cos in (("dev", dev_cos), ("test", test_cos)):
        ps = sorted(p["pair"] for p in pairs if p["company"] in cos)
        tenk = sorted(p["pair"] for p in pairs if p["company"] in cos and p["form"] == "10-K")
        out[name] = {
            "companies": sorted(cos),
            "pairs": ps,
            "risk_pairs": sorted(rng.sample(tenk, RISK_PAIRS_PER_SPLIT)),
        }
    return out


def split_bytes(split: dict[str, dict[str, list[str]]]) -> bytes:
    return (json.dumps(split, indent=2, sort_keys=True) + "\n").encode()


def file_sha256(path: Path = SPLIT_FILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split(path: Path = SPLIT_FILE) -> dict[str, dict[str, list[str]]]:
    data: dict[str, dict[str, list[str]]] = json.loads(path.read_text())
    return data


def write_split(s: Session) -> str:
    """Write the split once. Refuses to overwrite: the test split is locked (ADR 0035)."""
    if SPLIT_FILE.exists():
        raise SystemExit(f"{SPLIT_FILE} exists; the split is locked (ADR 0035).")
    SPLIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    SPLIT_FILE.write_bytes(split_bytes(make_split(corpus_pairs(s))))
    return file_sha256()


# --- numeric labelling sheet (ADR 0010) ------------------------------------------

SHEET_CONCEPTS = (
    "Revenue",
    "NetIncome",
    "OperatingIncome",
    "TotalAssets",
    "OperatingCashFlow",
    "EPSDiluted",
    "StockholdersEquity",
)
NUMERIC_SHEET = CHANGES_DIR / "numeric_sheet.csv"
NUMERIC_COLUMNS = [
    "split",
    "pair",
    "concept",
    "unit",
    "scale",
    "new_period_end",
    "old_period_end",
    # XBRL values shown at `scale`, with the 1-based PDF page where the locator found each
    "xbrl_new_current",
    "new_current_pdf_page",
    "xbrl_new_prior",
    "new_prior_pdf_page",
    "xbrl_old_current",
    "old_current_pdf_page",
    # to fill in: "ok", a corrected value at `scale`, or "na" (not in the filing)
    "check_new_current",
    "check_new_prior",
    "check_old_current",
    "note",
]


def _shown(v: Any, scale: Any) -> str:
    from decimal import Decimal

    if v is None:
        return ""
    q = Decimal(v) / Decimal(scale)
    s = format(q.normalize(), "f")
    return s


def numeric_sheet_rows(s: Session) -> list[dict[str, str]]:
    from decimal import Decimal

    from tieout.changes.comparable import load_filings, pairs
    from tieout.changes.locate import locate
    from tieout.changes.numeric import concept_values
    from tieout.ingest.pipeline import load_units

    split = load_split()
    which = {p: name for name in ("dev", "test") for p in split[name]["pairs"]}
    rows = []
    for n, o in pairs(load_filings(s)):
        nd, od = s.get(DocumentRow, n.id), s.get(DocumentRow, o.id)
        assert nd is not None and od is not None
        pid = pair_id(nd.title, od.title)
        un, uo = load_units(nd.raw_hash), load_units(od.raw_hash)
        for c in SHEET_CONCEPTS:
            cv = concept_values(s, n, o, c, nd.accession_no, od.accession_no)
            scale = Decimal(1) if cv.unit == "USD/shares" else Decimal(10) ** 6

            def page(
                units: list[dict[str, Any]], r: Any, concept: str = c, unit: str = cv.unit
            ) -> str:
                if r.status != "found":
                    return ""
                loc = locate(units, r.value, concept, unit)
                return str(loc.page_no + 1) if loc else ""

            rows.append(
                {
                    "split": which[pid],
                    "pair": pid,
                    "concept": c,
                    "unit": cv.unit,
                    "scale": "1" if scale == 1 else "1000000",
                    "new_period_end": str(n.period_end),
                    "old_period_end": str(o.period_end),
                    "xbrl_new_current": _shown(cv.new_current.value, scale),
                    "new_current_pdf_page": page(un, cv.new_current),
                    "xbrl_new_prior": _shown(cv.new_prior.value, scale),
                    "new_prior_pdf_page": page(un, cv.new_prior),
                    "xbrl_old_current": _shown(cv.old_current.value, scale),
                    "old_current_pdf_page": page(uo, cv.old_current),
                    "check_new_current": "",
                    "check_new_prior": "",
                    "check_old_current": "",
                    "note": "",
                }
            )
    rows.sort(key=lambda r: (r["split"], r["pair"], SHEET_CONCEPTS.index(r["concept"])))
    return rows


def write_numeric_sheet(s: Session) -> int:
    """Write the sheet once; refuses to overwrite (it holds the user's labels)."""
    import csv

    if NUMERIC_SHEET.exists():
        raise SystemExit(f"{NUMERIC_SHEET} exists; it holds hand labels, not overwriting.")
    rows = numeric_sheet_rows(s)
    with NUMERIC_SHEET.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=NUMERIC_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


# --- risk-factor labelling sheet (ADRs 0032, 0035) -----------------------------------

RISK_SHEET = CHANGES_DIR / "risk_sheet.csv"
RISK_COLUMNS = [
    "split",
    "pair",
    "line",
    "proposed",  # matched | added | removed (Claude's alignment, from the matcher)
    "old_idx",
    "old_title",
    "old_pdf_page",
    "new_idx",
    "new_title",
    "new_pdf_page",
    "score",
    "text_sim",
    # to fill in: gold_partner = ok | none | old:<idx> | new:<idx>;
    # gold_change (pairs only) = unchanged | minor | material
    "gold_partner",
    "gold_change",
    "note",
]


def risk_pair_items(s: Session, pid: str) -> tuple[list[Any], list[Any]]:
    """(old items, new items) of a risk pair, split exactly as the detector splits them."""
    from sqlalchemy import select

    from tieout.changes.risk import split_items
    from tieout.ingest.pipeline import load_units

    new_t, old_t = pid.split("__vs__")
    out = []
    for title in (old_t, new_t):
        d = s.scalar(select(DocumentRow).where(DocumentRow.title == title))
        assert d is not None, title
        out.append(split_items(load_units(d.raw_hash)))
    return out[0], out[1]


def risk_sheet_rows(s: Session, embedder: Any, meter: Any) -> list[dict[str, str]]:
    from tieout.changes.risk import embed_items, match_items

    split = load_split()
    rows: list[dict[str, str]] = []
    for name in ("dev", "test"):
        for pid in split[name]["risk_pairs"]:
            old, new = risk_pair_items(s, pid)
            vectors = embed_items(old + new, embedder, meter)
            for i, m in enumerate(match_items(old, new, vectors)):
                rows.append(
                    {
                        "split": name,
                        "pair": pid,
                        "line": str(i),
                        "proposed": m.kind,
                        "old_idx": str(m.old.idx) if m.old else "",
                        "old_title": m.old.title if m.old else "",
                        "old_pdf_page": str(m.old.page_no + 1) if m.old else "",
                        "new_idx": str(m.new.idx) if m.new else "",
                        "new_title": m.new.title if m.new else "",
                        "new_pdf_page": str(m.new.page_no + 1) if m.new else "",
                        "score": f"{m.score:.3f}" if m.score is not None else "",
                        "text_sim": f"{m.text_sim:.3f}" if m.text_sim is not None else "",
                        "gold_partner": "",
                        "gold_change": "",
                        "note": "",
                    }
                )
    return rows


def write_risk_sheet(s: Session, embedder: Any, meter: Any) -> int:
    """Write the sheet once; refuses to overwrite (it holds the user's labels)."""
    import csv

    if RISK_SHEET.exists():
        raise SystemExit(f"{RISK_SHEET} exists; it holds hand labels, not overwriting.")
    rows = risk_sheet_rows(s, embedder, meter)
    with RISK_SHEET.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=RISK_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main() -> None:
    import argparse

    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="change-detection eval set (ADR 0035)")
    ap.add_argument("cmd", choices=["split", "numeric-sheet", "risk-sheet"])
    a = ap.parse_args()
    with session_factory()() as sess:
        if a.cmd == "split":
            print(write_split(sess))
        elif a.cmd == "numeric-sheet":
            print(f"{write_numeric_sheet(sess)} rows -> {NUMERIC_SHEET}")
        else:  # paid: embeds the risk items of the 4 risk pairs (≈ $0.001, cached)
            from tieout.index.embeddings import Embedder
            from tieout.llm.base import CostMeter

            meter = CostMeter()
            n = write_risk_sheet(sess, Embedder(), meter)
            print(f"{n} lines -> {RISK_SHEET}; cost ${meter.total_usd():.4f}")


if __name__ == "__main__":
    main()
