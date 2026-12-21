"""The FinanceBench test split is locked (ADR 0013). Changing it must fail CI."""

import json
import re

from tieout.config import EVALS_DIR
from tieout.evals.split import SPLIT_FILE, file_sha256


def test_split_hash_matches_lock() -> None:
    locked = (EVALS_DIR / "LOCKED_TEST.md").read_text()
    m = re.search(r"financebench/split\.json \| `([0-9a-f]{64})`", locked)
    assert m, "lock entry missing"
    assert file_sha256(SPLIT_FILE) == m.group(1)


def test_split_shape() -> None:
    split = json.loads(SPLIT_FILE.read_text())
    assert len(split["dev"]) == 75
    assert len(split["test"]) == 75
    assert not set(split["dev"]) & set(split["test"])


def test_municipal_split_and_questions_locked() -> None:
    """Stage 7 (ADR 0066): the split and both question files it names are frozen."""
    from tieout.evals.municipal import NARRATIVE_FILE, NUMERIC_FILE
    from tieout.evals.municipal import SPLIT_FILE as MUNI_SPLIT

    locked = (EVALS_DIR / "LOCKED_TEST.md").read_text()
    for path in (MUNI_SPLIT, NUMERIC_FILE, NARRATIVE_FILE):
        rel = path.relative_to(EVALS_DIR.parent).as_posix()
        m = re.search(re.escape(rel) + r" \|(?: [^|]* \|)?? `([0-9a-f]{64})`", locked)
        assert m, f"lock entry missing for {rel}"
        assert file_sha256(path) == m.group(1), f"{rel} changed after it was locked"
    split = json.loads(MUNI_SPLIT.read_text())
    assert len(split["dev"]) == len(split["test"]) == 45
    assert not set(split["dev"]) & set(split["test"])
