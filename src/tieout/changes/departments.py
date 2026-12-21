"""Department / program renames between budget years (TASKS.md stage 7).

The map lives in evals/municipal/departments.yaml. Claude suggests entries from the
budget books; only entries the user marks `status: confirmed` are used. A rename,
merge, split or restructure links every old name to every new name of one entity, so
`names_for(entity, name)` returns all the names one unit has gone by: a question or a
budget comparison that uses either year's name can find the other year's pages.

    uv run python -m tieout.changes.departments      # validate and summarise the map
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tieout.config import EVALS_DIR

MAP_FILE = EVALS_DIR / "municipal" / "departments.yaml"
KINDS = {"rename": (1, 1), "merge": (2, 1), "split": (1, 2), "restructure": (2, 2)}
BASES = ("stated", "services", "name")
STATUSES = ("suggested", "confirmed", "rejected")


@dataclass(frozen=True)
class Change:
    entity: str
    id: str
    years: tuple[int, int]
    kind: str
    old: tuple[str, ...]
    new: tuple[str, ...]
    basis: str
    evidence: tuple[tuple[str, int], ...]
    status: str
    note: str = ""


def _norm(name: str) -> str:
    return " ".join(name.lower().replace("&", "and").split())


def _change(entity: str, e: dict[str, Any], titles: set[str] | None) -> Change:
    cid = e.get("id", "?")
    kind = e["kind"]
    if kind not in KINDS:
        raise ValueError(f"{cid}: kind {kind!r} not in {sorted(KINDS)}")
    old, new = tuple(e["old"]), tuple(e["new"])
    min_old, min_new = KINDS[kind]
    if len(old) < min_old or len(new) < min_new or (kind == "rename" and len(old) != 1):
        raise ValueError(f"{cid}: a {kind} needs {min_old}+ old and {min_new}+ new names")
    if e["basis"] not in BASES:
        raise ValueError(f"{cid}: basis {e['basis']!r} not in {BASES}")
    if e["status"] not in STATUSES:
        raise ValueError(f"{cid}: status {e['status']!r} not in {STATUSES}")
    y0, y1 = (int(y) for y in e["years"])
    if y1 <= y0:
        raise ValueError(f"{cid}: years must increase")
    ev = tuple((str(t), int(p)) for t, p in e["evidence"])
    if titles is not None:
        unknown = [t for t, _ in ev if t not in titles]
        if unknown:
            raise ValueError(f"{cid}: evidence names unknown documents {unknown}")
    if any(p < 1 for _, p in ev):
        raise ValueError(f"{cid}: evidence pages are 1-based PDF pages")
    return Change(
        entity, cid, (y0, y1), kind, old, new, e["basis"], ev, e["status"], e.get("note", "")
    )


def load(path: Path = MAP_FILE, titles: set[str] | None = None) -> list[Change]:
    """Every entry, validated. `titles` (document titles) checks the evidence refs."""
    raw = yaml.safe_load(path.read_text()) or {}
    out = [_change(ent, e, titles) for ent, entries in raw.items() for e in entries]
    ids = [c.id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate change ids")
    return out


def names_for(changes: list[Change], entity: str, name: str) -> set[str]:
    """All names linked to `name` by confirmed changes (itself included), transitively."""
    graph: dict[str, set[str]] = defaultdict(set)
    label: dict[str, str] = {}
    for c in changes:
        if c.entity != entity or c.status != "confirmed":
            continue
        members = c.old + c.new
        for a in members:
            label.setdefault(_norm(a), a)
            graph[_norm(a)].update(_norm(b) for b in members)
    start = _norm(name)
    seen, todo = {start}, [start]
    while todo:
        for nxt in graph[todo.pop()] - seen:
            seen.add(nxt)
            todo.append(nxt)
    return {label.get(n, name) for n in seen}


def main() -> None:
    from tieout.ingest.municipal import load_sources

    changes = load(titles={s.title for s in load_sources()})
    by: dict[tuple[str, str], int] = defaultdict(int)
    for c in changes:
        by[(c.entity, c.status)] += 1
    for (ent, st), n in sorted(by.items()):
        print(f"{ent}: {n} {st}")
    weak = [c.id for c in changes if c.basis == "name" and c.status == "suggested"]
    print(f"{len(changes)} entries; {len(weak)} suggested on names alone: {', '.join(weak)}")


if __name__ == "__main__":
    main()
