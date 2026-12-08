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
