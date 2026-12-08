from tieout.retrieval.dense import Filters, Retrieved
from tieout.retrieval.filters import extract, match_entities, match_years, relaxations
from tieout.retrieval.fts import or_query
from tieout.retrieval.fusion import rrf

ENTS = [
    (1, "Johnson & Johnson"),
    (2, "Coca-Cola"),
    (3, "Block"),
    (4, "3M"),
    (5, "MGM Resorts"),
    (6, "AES Corporation"),
]


def test_entities() -> None:
    assert match_entities("Are JnJ's FY2022 financials strong?", ENTS) == (1,)
    assert match_entities("What is Coca Cola's FY2021 COGS?", ENTS) == (2,)
    assert match_entities("What was 3M's capex?", ENTS) == (4,)
    assert match_entities("MGM's interest coverage", ENTS) == (5,)
    assert match_entities("What is AES's leverage?", ENTS) == (6,)
    assert match_entities("Did Block grow?", ENTS) == (3,)
    assert match_entities("A block of shares was sold.", ENTS) == ()


def test_years() -> None:
    assert match_years("FY2017 - FY2019 3 year average") == (2017, 2019)
    assert match_years("as of FY22") == (2022,)
    assert match_years("between FY 2023 and Q2 of FY2024") == (2023, 2024)
    assert match_years("no year here, 12345 units") == ()


def test_relaxations() -> None:
    f = extract("JnJ FY2022 revenue", ENTS)
    assert relaxations(f) == [f, Filters(entity_ids=(1,)), Filters()]
    assert relaxations(Filters()) == [Filters()]


def test_or_query_is_quoted() -> None:
    assert or_query("3M's capex | drop ! (x)") == "'3m' | 'capex' | 'drop' | 'x'"
    assert or_query("?!") == ""


def _r(cid: int) -> Retrieved:
    return Retrieved(cid, "d", 0, "c", 0.0)


def test_rrf() -> None:
    fused = rrf([[_r(1), _r(2), _r(3)], [_r(3), _r(1)]], k=60)
    assert [r.chunk_id for r in fused] == [1, 3, 2]
    assert fused[0].score == 1 / 61 + 1 / 62
    assert [r.chunk_id for r in rrf([[_r(1), _r(2)]], top=1)] == [1]
