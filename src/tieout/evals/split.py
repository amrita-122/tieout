"""Locked FinanceBench dev/test split (ADR 0013).

50/50, stratified by question_type, split by question, fixed seed. The split
file's SHA-256 is recorded in evals/LOCKED_TEST.md and asserted by a test, so
any change to the split fails CI.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from tieout.config import EVALS_DIR
from tieout.evals.financebench import Question, load_questions

SPLIT_FILE = EVALS_DIR / "financebench" / "split.json"
SEED = 20261207
DEV_FRACTION = 0.5


def make_split(questions: list[Question], seed: int = SEED) -> dict[str, list[str]]:
    by_type: dict[str, list[str]] = defaultdict(list)
    for q in questions:
        by_type[q.question_type].append(q.id)
    rng = random.Random(seed)
    dev: list[str] = []
    test: list[str] = []
    for qtype in sorted(by_type):
        ids = sorted(by_type[qtype])
        rng.shuffle(ids)
        n_dev = round(len(ids) * DEV_FRACTION)
        dev += ids[:n_dev]
        test += ids[n_dev:]
    return {"dev": sorted(dev), "test": sorted(test)}


def split_bytes(split: dict[str, list[str]]) -> bytes:
    return (json.dumps(split, indent=2, sort_keys=True) + "\n").encode()


def file_sha256(path: Path = SPLIT_FILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split(path: Path = SPLIT_FILE) -> dict[str, list[str]]:
    data: dict[str, list[str]] = json.loads(path.read_text())
    return data


def write_split() -> str:
    """Write the split once. Refuses to overwrite: the test split is locked."""
    if SPLIT_FILE.exists():
        raise SystemExit(f"{SPLIT_FILE} exists; the split is locked (ADR 0013).")
    SPLIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    SPLIT_FILE.write_bytes(split_bytes(make_split(load_questions())))
    return file_sha256()


if __name__ == "__main__":
    print(write_split())
