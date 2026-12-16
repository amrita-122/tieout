"""The change-detection test split is locked (ADR 0035). Changing it must fail CI."""

import re

from tieout.config import EVALS_DIR
from tieout.evals.changes import SPLIT_FILE, file_sha256, load_split


def test_change_split_hash_matches_lock() -> None:
    locked = (EVALS_DIR / "LOCKED_TEST.md").read_text()
    m = re.search(r"changes/split\.json \| `([0-9a-f]{64})`", locked)
    assert m, "lock entry missing"
    assert file_sha256(SPLIT_FILE) == m.group(1)


def test_change_split_shape() -> None:
    sp = load_split()
    assert not set(sp["dev"]["companies"]) & set(sp["test"]["companies"])
    assert len(sp["dev"]["pairs"]) + len(sp["test"]["pairs"]) == 16
    for part in ("dev", "test"):
        assert len(sp[part]["risk_pairs"]) == 2
        assert set(sp[part]["risk_pairs"]) <= set(sp[part]["pairs"])
        assert all("10K" in p for p in sp[part]["risk_pairs"])  # ADR 0032
