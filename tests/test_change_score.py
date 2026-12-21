"""Change-detection scorer on synthetic labels (offline)."""

import math
from decimal import Decimal

from tieout.evals.change_score import (
    RiskGold,
    checked_value,
    numeric_gold,
    prf,
    risk_gold,
    score_risk_sets,
    wilson,
)


def row(
    pair: str,
    concept: str,
    cur: str,
    prior: str,
    old: str,
    checks: tuple[str, str, str],
    unit: str = "USD",
) -> dict[str, str]:
    return {
        "pair": pair,
        "concept": concept,
        "unit": unit,
        "scale": "1000000" if unit == "USD" else "1",
        "xbrl_new_current": cur,
        "xbrl_new_prior": prior,
        "xbrl_old_current": old,
        "check_new_current": checks[0],
        "check_new_prior": checks[1],
        "check_old_current": checks[2],
    }


def test_checked_value() -> None:
    r = row("p", "Revenue", "14189", "14082", "14082", ("ok", "14,000", "na"))
    assert checked_value(r, "new_current") == (True, Decimal(14189e6))
    assert checked_value(r, "new_prior") == (True, Decimal(14000e6))
    assert checked_value(r, "old_current") == (True, None)
    assert checked_value(r | {"check_new_current": ""}, "new_current") == (False, None)


def test_numeric_gold_uses_checked_values_not_xbrl() -> None:
    rows = [
        row("p", "Revenue", "14189", "14082", "14082", ("ok", "ok", "ok")),  # +0.8%: no
        row("p", "NetIncome", "1316", "1906", "1906", ("ok", "ok", "ok")),  # -31%: yes
        # XBRL says 1100 vs 1000 (+10%), but the filing shows 1050: not material
        row("p", "OperatingIncome", "1100", "1000", "1000", ("1050", "ok", "ok")),
        # restated: new filing's prior 950 vs old filing 1000
        row("p", "TotalAssets", "1000", "950", "1000", ("ok", "ok", "ok")),
        row("p", "EPSDiluted", "1.54", "1.28", "1.28", ("ok", "", "ok"), unit="USD/shares"),
        row("q", "Revenue", "1", "1", "1", ("ok", "ok", "ok")),  # other split
    ]
    g = numeric_gold(rows, {"p"})
    assert g.material == {("p", "NetIncome")}
    assert g.restated == {("p", "TotalAssets")}
    assert len(g.universe) == 4 and g.unlabelled == [("p", "EPSDiluted")]


def test_prf_and_false_flag_rate() -> None:
    u = {("p", "a"), ("p", "b"), ("p", "c"), ("p", "d")}
    m = prf({("p", "a"), ("p", "b")}, {("p", "a"), ("p", "c")}, u)
    assert (m["tp"], m["fp"], m["fn"]) == (1, 1, 1)
    assert m["precision"] == 0.5 and m["recall"] == 0.5 and m["false_flag_rate"] == 0.5
    assert math.isnan(prf(set(), set(), u)["precision"])
    lo, hi = wilson(1, 2)
    assert 0 < lo < 0.5 < hi < 1


def test_risk_gold_from_corrected_alignment() -> None:
    def line(o: str, n: str, partner: str, change: str = "") -> dict[str, str]:
        return {
            "pair": "p",
            "old_idx": o,
            "new_idx": n,
            "gold_partner": partner,
            "gold_change": change,
        }

    rows = [
        line("0", "0", "ok", "unchanged"),
        line("1", "1", "ok", "material"),
        line("2", "2", "none"),  # proposed match was wrong: 2 removed, new 2 added
        line("", "3", "old:3", "minor"),  # proposed "added" actually matches old 3
        line("3", "", "new:3", "minor"),
        line("4", "", "ok"),  # truly removed
    ]
    g = risk_gold(rows, {"p"})
    assert g.added == {("p", "2")}
    assert g.removed == {("p", "2"), ("p", "4")}
    assert g.changed == {("p", "1")}
    s = score_risk_sets(
        g, {"added": {("p", "2"), ("p", "3")}, "removed": {("p", "4")}, "changed": {("p", "1")}}
    )
    assert s["risk_added"]["precision"] == 0.5 and s["risk_removed"]["recall"] == 0.5
    assert s["risk_changed"]["f1"] == 1.0
    assert isinstance(g, RiskGold)
