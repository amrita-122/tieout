"""Department rename map (changes/departments.py; TASKS.md stage 7)."""

from pathlib import Path

import pytest

from tieout.changes.departments import load, names_for
from tieout.ingest.municipal import load_sources


def test_shipped_map_is_valid() -> None:
    changes = load(titles={s.title for s in load_sources()})
    assert {c.entity for c in changes} >= {"Town of Oakville", "City of Burlington"}
    assert all(c.status in ("suggested", "confirmed", "rejected") for c in changes)


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "d.yaml"
    p.write_text(body)
    return p


ENTRY = """
"Town of X":
  - id: a
    years: [2024, 2025]
    kind: merge
    old: ["Planning Services", "Development Services"]
    new: ["Planning and Development"]
    basis: services
    evidence: [[X_2024_BUDGET, 50]]
    status: {status}
  - id: b
    years: [2025, 2026]
    kind: rename
    old: ["Planning & Development"]
    new: ["Growth Management"]
    basis: stated
    evidence: [[X_2025_BUDGET, 9]]
    status: confirmed
"""


def test_names_follow_confirmed_changes_only(tmp_path: Path) -> None:
    confirmed = load(_write(tmp_path, ENTRY.format(status="confirmed")))
    # transitive, "&" == "and", and both merged units reach the later name
    assert names_for(confirmed, "Town of X", "development services") >= {
        "Planning Services",
        "Planning and Development",
        "Growth Management",
    }
    suggested = load(_write(tmp_path, ENTRY.format(status="suggested")))
    assert names_for(suggested, "Town of X", "Development Services") == {"Development Services"}
    assert names_for(confirmed, "Town of Y", "Planning Services") == {"Planning Services"}


@pytest.mark.parametrize(
    "bad",
    [
        ("kind: merge", "kind: fold"),
        ('old: ["Planning Services", "Development Services"]', 'old: ["Planning Services"]'),
        ("[[X_2024_BUDGET, 50]]", "[[X_2024_BUDGET, 0]]"),
        ("years: [2024, 2025]", "years: [2025, 2024]"),
    ],
)
def test_bad_entries_are_refused(tmp_path: Path, bad: tuple[str, str]) -> None:
    with pytest.raises(ValueError):
        load(_write(tmp_path, ENTRY.format(status="confirmed").replace(*bad, 1)))


def test_unknown_evidence_document_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown documents"):
        load(_write(tmp_path, ENTRY.format(status="confirmed")), titles={"X_2024_BUDGET"})


def test_department_variants_swap_names() -> None:
    """ADR 0069: with the toggle on, a question naming a department is also searched
    under that department's other-year names; off, nothing changes."""
    from tieout.pipelines.rag import RagPipeline

    pipe = RagPipeline.__new__(RagPipeline)  # no DB: set only what the method reads
    pipe.entities = [(1, "Town of Oakville"), (2, "Apple")]
    pipe.municipal_ids = frozenset({1})
    pipe._dept_changes = [c for c in load() if c.status == "confirmed"]
    q = "What did the Town of Oakville budget for Strategic Business Services in 2025?"
    pipe.rc = {"department_aliases": False}
    assert pipe.department_variants(q) == []
    pipe.rc = {"department_aliases": True}
    assert pipe.department_variants(q) == [
        "What did the Town of Oakville budget for Business Support Services in 2025?"
    ]
    amp = "What did the Town of Oakville spend on Parks and Open Space in 2024?"
    assert any("Parks & Open Space" in v for v in pipe.department_variants(amp))
    assert pipe.department_variants("What did Apple spend on Parks and Open Space?") == []
