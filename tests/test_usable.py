from tieout.evals.usable import overlap


def test_overlap_full_and_none() -> None:
    assert overlap("Net income 5,363", "Consolidated ... net income $ 5,363 ...") == 1.0
    assert overlap("revenue grew", "nothing relevant here") == 0.0
    assert overlap("", "anything") == 0.0


def test_overlap_counts_multiset() -> None:
    assert overlap("cash cash cash", "cash") == 1 / 3
