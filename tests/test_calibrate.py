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


def test_faithfulness_context_and_score() -> None:
    from typing import Any

    from pydantic import BaseModel

    from tieout.evals.faithfulness import context_text, faithfulness
    from tieout.llm.base import LLMResponse, Usage

    info = {
        "answer": {
            "facts": [
                {
                    "id": "F1",
                    "entity": "Nike",
                    "concept": "Revenue",
                    "period": "FY2023",
                    "value": "51217000000",
                    "unit": "USD",
                }
            ],
            "calculations": [{"id": "K1", "formula": "(a - b) / b * 100 = 9.6"}],
        }
    }
    ctx = context_text([{"content": "Revenue rose.", "doc_name": "NIKE", "page_no": 3}], info)
    assert "[F1] Nike Revenue FY2023" in ctx and '<document id="C1" source="NIKE" page="3">' in ctx

    class LLM:
        def parse(self, *, schema: type[BaseModel], model: str, **kw: Any) -> Any:
            out = {
                "claims": [
                    {"claim": "a", "label": "supported"},
                    {"claim": "b", "label": "unsupported"},
                ]
            }
            return schema.model_validate(out), LLMResponse("", Usage(model=model))

    score, n, _ = faithfulness(LLM(), "m", "answer", ctx)  # type: ignore[arg-type]
    assert (score, n) == (0.5, 2)


def test_score_skips_a_sheet_name_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sheet, key, res = tmp_path / "labels.csv", tmp_path / "key.json", tmp_path / "R.md"
    sheet.write_text(
        "labels\r\nn,run,id,question,gold_answer,candidate_answer,label,note\r\n"
        "1,r,a,q,g,c,Correct,\r\n2,r,b,q,g,c,abstained,\r\n"
    )
    key.write_text(json.dumps({"r:a": "correct", "r:b": "incorrect"}))
    monkeypatch.setattr(calibrate, "SHEET", sheet)
    monkeypatch.setattr(calibrate, "KEY", key)
    monkeypatch.setattr(calibrate, "RESULTS", res)
    out = calibrate.score()
    assert out["n"] == 2 and out["agreement"] == 0.5


def test_run_does_not_shadow_the_faithfulness_judge() -> None:
    import inspect

    from tieout.evals import run as run_mod

    assert "faithfulness" not in inspect.signature(run_mod.run).parameters
    assert callable(vars(run_mod)["faithfulness"])
