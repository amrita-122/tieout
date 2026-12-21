"""Comparable-filing rule (changes/comparable.py)."""

from datetime import date

import pytest
from sqlalchemy.exc import OperationalError

from tieout.changes.comparable import Filing, is_consecutive, pairs, previous_comparable


def f(
    i: int,
    form: str,
    fp: str,
    end: date,
    *,
    ent: int = 1,
    status: str = "active",
    supersedes: int | None = None,
) -> Filing:
    return Filing(i, ent, form, fp, end, status, supersedes)


K21 = f(1, "10-K", "FY2021", date(2021, 12, 31))
K22 = f(2, "10-K", "FY2022", date(2022, 12, 31))
K24 = f(3, "10-K", "FY2024", date(2024, 12, 31))
Q2_22 = f(4, "10-Q", "FY2022 Q2", date(2022, 6, 30))
Q1_23 = f(5, "10-Q", "FY2023 Q1", date(2023, 3, 31))
Q2_23 = f(6, "10-Q", "FY2023 Q2", date(2023, 6, 30))
ALL = [K21, K22, K24, Q2_22, Q1_23, Q2_23]


def test_10k_compares_to_previous_10k() -> None:
    assert previous_comparable(K22, ALL) == K21
    assert previous_comparable(K21, ALL) is None


def test_gap_year_has_a_comparable_but_not_a_consecutive_pair() -> None:
    assert previous_comparable(K24, ALL) == K22
    assert not is_consecutive(K24, K22)
    assert (K24, K22) not in pairs(ALL)


def test_10q_compares_to_same_quarter_a_year_earlier() -> None:
    assert previous_comparable(Q2_23, ALL) == Q2_22
    assert previous_comparable(Q1_23, ALL) is None  # no Q1 2022 in the set


def test_forms_never_mix() -> None:
    assert previous_comparable(K22, [Q2_22, Q2_23]) is None
    eight_k = f(9, "8-K", "FY2022", date(2022, 12, 31))
    assert previous_comparable(eight_k, ALL + [eight_k]) is None


def test_amendment_replaces_its_original() -> None:
    k21a = f(7, "10-K/A", "FY2021", date(2021, 12, 31), supersedes=1)
    fs = [K21, k21a, K22]
    assert previous_comparable(K22, fs) == k21a
    # the original no longer gets its own report; the amendment does not compare to it
    assert [(n.id, o.id) for n, o in pairs(fs)] == [(2, 7)]


def test_partial_amendment_is_never_a_base_or_a_report() -> None:
    # ADR 0071: unlinked "/A" next to its active original = partial (e.g. Part III only)
    k21a = f(7, "10-K/A", "FY2021", date(2021, 12, 31))
    k22a = f(8, "10-K/A", "FY2022", date(2022, 12, 31))
    fs = [K21, k21a, K22, k22a]
    assert previous_comparable(K22, fs) == K21
    assert [(n.id, o.id) for n, o in pairs(fs)] == [(2, 1)]


def test_lone_amendment_without_an_original_is_used() -> None:
    k21a = f(7, "10-K/A", "FY2021", date(2021, 12, 31))
    assert previous_comparable(K22, [k21a, K22]) == k21a


def test_superseded_and_other_entities_are_skipped() -> None:
    old = f(1, "10-K", "FY2021", date(2021, 12, 31), status="superseded")
    other = f(8, "10-K", "FY2021", date(2021, 12, 31), ent=2)
    assert previous_comparable(K22, [old, other, K22]) is None


def test_52_53_week_years_count_as_consecutive() -> None:
    a = f(1, "10-K", "FY2015", date(2015, 11, 27))
    b = f(2, "10-K", "FY2016", date(2016, 12, 2))
    assert is_consecutive(b, a)


@pytest.mark.db
def test_corpus_has_the_16_adr_0035_pairs() -> None:
    from sqlalchemy import select

    from tieout.changes.comparable import report_pairs
    from tieout.db import DocumentRow, session_factory

    try:
        with session_factory()() as s:
            live = set(
                s.scalars(
                    select(DocumentRow.id).where(
                        DocumentRow.source_url.like("https://www.sec.gov/Archives/%")
                    )
                )
            )
            # the ADR 0035 set is corpus-to-corpus SEC filings; live EDGAR filings and the
            # stage-7 municipal statements (FS) add pairs on top
            got = [
                (n, o)
                for n, o in report_pairs(s)
                if n.id not in live and o.id not in live and n.base_form != "FS"
            ]
    except OperationalError:
        pytest.skip("local Postgres not running")
    if not got:
        pytest.skip("corpus not ingested")
    assert len(got) == 16
    assert sum(1 for n, _ in got if n.base_form == "10-Q") == 1
    assert len({n.entity_id for n, _ in got}) == 11


def test_municipal_statements_compare_year_over_year() -> None:
    a = Filing(1, 7, "FS", "FY2023", date(2023, 12, 31))
    b = Filing(2, 7, "FS", "FY2024", date(2024, 12, 31))
    budget = Filing(3, 7, "BUDGET", "FY2024", date(2024, 12, 31))
    assert previous_comparable(b, [a, b, budget]) == a
    assert pairs([a, b, budget]) == [(b, a)]
    assert previous_comparable(budget, [a, b, budget]) is None  # budgets: no numeric report
