"""Judge calibration sheet: stratified blind sample, agreement and kappa."""

import csv
import json
from pathlib import Path

import pytest

from tieout.evals import calibrate


def test_kappa() -> None:
    assert calibrate.kappa([("a", "a"), ("b", "b")]) == 1.0
    assert calibrate.kappa([("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")]) == 0.0


def test_prepare_and_score(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    rows = [
        {"id": f"q{i}", "question": "Q", "gold": "G", "answer": "A", "verdict": v}
        for i, v in enumerate(["correct"] * 15 + ["incorrect"] * 12 + ["abstained"] * 15)
    ]
    (runs / "run_9_x_dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(calibrate, "RUNS_DIR", runs)
    monkeypatch.setattr(calibrate, "SHEET", tmp_path / "labels.csv")
    monkeypatch.setattr(calibrate, "KEY", tmp_path / "key.json")
    monkeypatch.setattr(calibrate, "RESULTS", tmp_path / "RESULTS.md")
    picked = calibrate.prepare(runs=("run_9_x_dev.jsonl",))
    assert len(picked) == 30 and len({p["id"] for p in picked}) == 30
    sheet = list(csv.DictReader((tmp_path / "labels.csv").open()))
    assert all(r["label"] == "" for r in sheet) and "verdict" not in sheet[0]
    key = json.loads((tmp_path / "key.json").read_text())
    # label everything as the judge did except one
    for i, r in enumerate(sheet):
        r["label"] = key[f"{r['run']}:{r['id']}"] if i else "wrong-label-skipped"
    with (tmp_path / "labels.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sheet[0]))
        w.writeheader()
        w.writerows(sheet)
    out = calibrate.score()
    assert out["n"] == 29 and out["unlabelled"] == 1 and out["agreement"] == 1.0
    assert "Agreement **100.0%**" in (tmp_path / "RESULTS.md").read_text()


def test_prepare_refuses_test_split() -> None:
    with pytest.raises(AssertionError):
        calibrate.prepare(runs=("run_3_naive_test.jsonl",))
