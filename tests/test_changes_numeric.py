"""Numeric diffs, materiality, restatements and the value locator (offline)."""

from decimal import Decimal

from tieout.changes.locate import locate, parse_cell
from tieout.changes.numeric import ConceptValues, diff, is_material, is_restated
from tieout.facts.tools import FactResult, Provenance

D = Decimal


def fr(v: str | None, accn: str = "A") -> FactResult:
    if v is None:
        return FactResult("not_found", reason="x")
    prov = Provenance("xbrl", accn, "10-K", None, None, None)
    return FactResult("found", value=D(v), tag="us-gaap:X", period="p", provenance=prov)


def cv(new_cur: str | None, new_prior: str | None, old_cur: str | None) -> ConceptValues:
    return ConceptValues(
        "Revenue", "USD", "duration", fr(new_cur), fr(new_prior), fr(old_cur, "B"), "A", "B"
    )


def test_materiality_needs_pct_and_floor() -> None:
    assert is_material(D(100e6), D(111e6), "USD")
    assert not is_material(D(100e6), D(105e6), "USD")  # 5% < 10%
    assert not is_material(D(50e6), D(58e6), "USD")  # 16% but $8M < $10M floor
    assert is_material(D(1.28), D(1.54), "USD/shares")
    assert not is_material(D(0.10), D(0.14), "USD/shares")  # 40% but $0.04 < $0.05
    assert is_material(D(100), D(50), "USD", {"pct": 0.1, "floor": {}})  # decreases count
    assert is_material(D(0), D(20e6), "USD")


def test_yoy_uses_new_filings_comparative() -> None:
    (ch,) = diff(cv("14189e6", "14082e6", "14082e6"))
    assert ch.change_type == "numeric" and not ch.material
    assert ch.old_value == D("14082e6") and ch.meta["prior_source"] == "new_filing"


def test_yoy_falls_back_to_old_filing() -> None:
    (ch,) = diff(cv("1316e6", None, "1906e6"))
    assert ch.material and ch.meta["prior_source"] == "old_filing"
    assert ch.pct_change is not None and round(ch.pct_change, 3) == D("-0.310")


def test_restatement_detected_beyond_rounding() -> None:
    chs = diff(cv("110e6", "95e6", "100e6"))
    assert [c.change_type for c in chs] == ["numeric", "restatement"]
    rs = chs[1]
    assert rs.old_value == D("100e6") and rs.new_value == D("95e6")
    assert not is_restated(D("100000000"), D("100020000"))  # 0.02%: rounding
    assert is_restated(D("100000000"), D("100100000"))  # 0.1%


def test_missing_values_give_no_change() -> None:
    assert diff(cv(None, None, None)) == []


TABLE = {
    "kind": "table",
    "page_no": 23,
    "uid": 7,
    "section_path": "Item 7",
    "boxes": [{"page_no": 23, "l": 1, "t": 2, "r": 3, "b": 4}],
    "meta": {"scale": 1000000},
    "text": "| | 2022 | 2021 |\n| --- | --- | --- |\n| Net sales | 14,189 | 14082 |\n"
    "| Provision for income taxes | (411) | -491 |\n| Diluted | 1.54 | 1.28 |",
}
STATEMENT = dict(TABLE, page_no=57, uid=9, section_path="Item 8. Financial Statements")


def test_parse_cell() -> None:
    assert parse_cell("14,189") == (D(14189), 0)
    assert parse_cell("(411)") == (D(411), 0)
    assert parse_cell("$ 1.54") == (D("1.54"), 2)
    assert parse_cell("(11)%") is None
    assert parse_cell("n/a") is None


def test_locate_matches_at_scale_and_prefers_item8() -> None:
    loc = locate([TABLE, STATEMENT], D("14189000000"), "Revenue")
    assert loc is not None and loc.page_no == 57 and loc.label_match
    assert loc.boxes == []  # STATEMENT reuses TABLE's boxes, which are for page 23
    loc = locate([TABLE], D("411000000"), "IncomeTaxExpense")
    assert loc is not None and loc.cell == "(411)"


def test_locate_eps_uses_unit_scale_and_misses_cleanly() -> None:
    loc = locate([TABLE], D("1.54"), "EPSDiluted", "USD/shares")
    assert loc is not None and loc.row_label == "Diluted" and loc.boxes
    assert locate([TABLE], D("999000000"), "Revenue") is None


def test_locate_falls_back_to_prose_with_currency_or_scale() -> None:
    prose = {
        "kind": "text",
        "page_no": 70,
        "uid": 3,
        "boxes": [{"page_no": 70}],
        "text": "Research and development costs were $0.9 billion in 2022 and 900 stores opened.",
    }
    loc = locate([TABLE, prose], D("900000000"), "ResearchAndDevelopment")
    assert loc is not None and loc.page_no == 70 and loc.cell.startswith("$0.9")
    # a bare "900" (no $ or scale word) never counts as $900 or $900M
    assert locate([dict(prose, text="900 stores opened.")], D("900000000"), "Revenue") is None


def test_equal_number_on_unrelated_line_is_not_evidence() -> None:
    other = dict(TABLE, text="| | 2022 |\n| --- | --- |\n| Other foreign currencies | 14,189 |")
    assert locate([other], D("14189000000"), "Revenue") is None
    note = {
        "kind": "text",
        "page_no": 3,
        "boxes": [],
        "text": "A loss in fair value of $0.8 billion.",
    }
    assert locate([note], D("800000000"), "ResearchAndDevelopment") is None


def test_every_alias_concept_has_label_words() -> None:
    from tieout.changes.locate import LABEL_WORDS
    from tieout.facts.aliases import CONCEPTS

    assert set(CONCEPTS) <= set(LABEL_WORDS)
