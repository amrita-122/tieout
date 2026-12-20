"""Labelling page backend (api/labels.py): validation mirrors the scorer, writes touch
only label columns, and the file stays a valid CSV. Temp copies only, never the real
sheets."""

import csv
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tieout.api import labels as L
from tieout.evals.change_score import checked_value


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    sheets = {}
    for k, p in L.SHEETS.items():
        sheets[k] = tmp_path / p.name
        shutil.copy(p, sheets[k])
    monkeypatch.setattr(L, "SHEETS", sheets)
    for k in sheets:  # start from blank labels, whatever the real sheets hold
        cols, rows = L._read(k)
        L._write(k, cols, [r | dict.fromkeys(L.EDITABLE[k], "") for r in rows])
    app = FastAPI()
    app.include_router(L.router)
    return TestClient(app)


def test_valid_values_match_the_scorer() -> None:
    assert L.valid("numeric", "check_new_current", " OK ") == "ok"
    assert L.valid("numeric", "check_new_prior", "na") == "na"
    assert L.valid("numeric", "check_old_current", "$1,234.5") == "$1,234.5"
    row = {"check_new_current": "$1,234.5", "scale": "1000000", "xbrl_new_current": "1"}
    assert checked_value(row, "new_current") == (True, Decimal(1234500000))  # the scorer reads it
    for bad in ("yes", "12a", "1.2.3"):
        with pytest.raises(ValueError):
            L.valid("numeric", "check_new_current", bad)
    assert L.valid("risk", "gold_partner", "Old:3") == "old:3"
    assert L.valid("risk", "gold_change", "Material") == "material"
    for f, bad in (("gold_partner", "old:x"), ("gold_change", "big"), ("pair", "x")):
        with pytest.raises(ValueError):
            L.valid("risk", f, bad)


def test_write_changes_only_label_columns(client: TestClient) -> None:
    before = list(csv.DictReader(L.SHEETS["numeric"].open()))
    r = client.put("/label/numeric/0", json={"values": {"check_new_current": "ok", "note": "x"}})
    assert r.status_code == 200 and r.json()["_done"] == "False"
    for v in ("check_new_prior", "check_old_current"):
        client.put("/label/numeric/0", json={"values": {v: "na"}})
    after = list(csv.DictReader(L.SHEETS["numeric"].open()))
    assert after[0]["check_new_current"] == "ok" and after[0]["note"] == "x"
    assert {k: v for k, v in after[0].items() if not k.startswith(("check_", "note"))} == {
        k: v for k, v in before[0].items() if not k.startswith(("check_", "note"))
    }
    assert after[1:] == before[1:]
    assert client.get("/label/numeric").json()["rows"][0]["_done"] == "True"


def test_bad_writes_are_refused(client: TestClient) -> None:
    assert client.put("/label/numeric/0", json={"values": {"pair": "x"}}).status_code == 422
    assert (
        client.put("/label/numeric/0", json={"values": {"check_new_current": "?"}}).status_code
        == 422
    )
    assert client.put("/label/numeric/9999", json={"values": {"note": ""}}).status_code == 404
    assert client.put("/label/other/0", json={"values": {}}).status_code == 422


def test_risk_done_rule(client: TestClient) -> None:
    rows = client.get("/label/risk").json()["rows"]
    pair = next(r for r in rows if r["old_idx"] and r["new_idx"])
    i = int(pair["_i"])
    r = client.put(f"/label/risk/{i}", json={"values": {"gold_partner": "ok"}}).json()
    assert r["_done"] == "False"  # a matched pair also needs gold_change
    r = client.put(f"/label/risk/{i}", json={"values": {"gold_change": "minor"}}).json()
    assert r["_done"] == "True"
    r = client.put(f"/label/risk/{i}", json={"values": {"gold_partner": "none"}}).json()
    assert r["_done"] == "True"  # not the same risk: no change label needed


def test_narrative_sheet_rules(client: TestClient) -> None:
    assert L.valid("narrative", "decision", " Approve ") == "approve"
    assert L.valid("narrative", "page_final", "12") == "12"
    for field, bad in (("decision", "maybe"), ("page_final", "0"), ("page_final", "p3")):
        with pytest.raises(ValueError):
            L.valid("narrative", field, bad)
    r = client.put("/label/narrative/0", json={"values": {"decision": "edit"}})
    assert r.status_code == 200 and r.json()["_done"] == "False"  # an edit must change something
    r = client.put("/label/narrative/0", json={"values": {"answer_final": "A better answer."}})
    assert r.json()["_done"] == "True"
    r = client.put("/label/narrative/1", json={"values": {"decision": "reject"}})
    assert r.json()["_done"] == "True"
    r = client.put("/label/narrative/1", json={"values": {"question": "rewritten"}})
    assert r.status_code == 422  # drafts themselves are not editable
