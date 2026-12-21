"""Municipal change reports (stage 7): FIR concepts, CAD materiality, statement wording."""

from decimal import Decimal

from tieout.changes.locate import locate
from tieout.changes.numeric import is_material
from tieout.facts.aliases import CONCEPTS, concepts_for


def test_concepts_for_entity_type() -> None:
    muni = concepts_for("municipality")
    assert {"Revenue", "AccumulatedSurplus", "DepreciationAndAmortization"} <= set(muni)
    assert "NetIncome" not in muni  # no FIR tag
    assert concepts_for("company") == tuple(CONCEPTS)  # SEC list unchanged


def test_cad_floor() -> None:
    m = Decimal(1_000_000)
    assert not is_material(Decimal(2) * m, Decimal("2.9") * m, "CAD")  # +45%, under $1M
    assert is_material(Decimal(20) * m, Decimal(23) * m, "CAD")  # +15%, $3M
    assert not is_material(Decimal(200) * m, Decimal(210) * m, "CAD")  # +5%


def _unit(rows: str) -> dict[str, object]:
    return {
        "kind": "table",
        "page_no": 6,
        "uid": "u1",
        "boxes": [],
        "meta": {"scale": 1000},
        "text": "|  | 2024 | 2023 |\n| --- | --- | --- |\n" + rows,
    }


def test_locate_uses_municipal_wording_for_cad() -> None:
    units = [_unit("| Amortization | 38809 | 36120 |\n| Other | 38809 | 1 |")]
    hit = locate(units, Decimal(38_809_116), "DepreciationAndAmortization", "CAD")
    assert hit is not None and hit.row_label == "Amortization" and hit.page_no == 6
    # SEC wording ("depreciation") would not accept the municipal line
    assert locate(units, Decimal(38_809_116), "DepreciationAndAmortization", "USD") is None


def test_fir_value_matches_printed_thousands_within_rounding() -> None:
    """ADR 0070: FIR 2,718,396,672 vs printed 2,718,398 (thousands) is the same figure to
    4 significant figures; the match is flagged approx. SEC (USD) matching is unchanged."""
    from tieout.changes.locate import fir_rounding

    units = [_unit("| Accumulated surplus | 2718398 | 2571412 |\n| Other | 2718398 | 1 |")]
    v = Decimal(2_718_396_672)
    hit = locate(units, v, "AccumulatedSurplus", "CAD")
    assert hit is not None and hit.approx and hit.row_label == "Accumulated surplus"
    assert locate(units, v, "AccumulatedSurplus", "USD") is None
    exact = locate(units, Decimal(2_718_398_000), "AccumulatedSurplus", "CAD")
    assert exact is not None and not exact.approx
    # beyond 4 significant figures: no match
    assert locate(units, Decimal(2_721_000_000), "AccumulatedSurplus", "CAD") is None
    assert fir_rounding(Decimal(5_044_000)) == Decimal(500)
