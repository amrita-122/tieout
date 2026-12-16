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


if __name__ == "__main__":
    from tieout.db import session_factory

    with session_factory()() as sess:
        print(write_split(sess))
