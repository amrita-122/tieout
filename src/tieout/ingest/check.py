"""Ingestion done-when check (TASKS.md › Stage 2 › Check).

1. Every FinanceBench document ingests (status ingested/unchanged).
2. Pages intact: one page row per PDF page, 0-based and contiguous; Docling saw every
   page; every gold evidence page exists. Documents with many empty pages are listed
   (ADR 0014: OCR is off, so a scanned PDF would show up here).
3. Table spot check: 20 seeded-random tables that need splitting; every part must start
   with the same header row. The sample is written to
   data/derived/checks/table_spotcheck.md for a human look.
4. Re-run is a no-op: a second ingest reports every document unchanged.

`python -m tieout.ingest.check` (exit code 1 on failure).
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from typing import Any

from sqlalchemy import func, select

from tieout.config import DERIVED_DIR
from tieout.db import DocumentRow, PageRow, session_factory
from tieout.evals.financebench import MANIFEST, load_questions
from tieout.ingest.pipeline import ingest_financebench, load_units, n_tokens
from tieout.ingest.tables import Table, split_table

SPOT_TOKENS = 400  # default table-part budget for the spot check
CHECK_DIR = DERIVED_DIR / "checks"


def _table(u: dict[str, Any]) -> Table:
    m = u["meta"]
    return Table(m["columns"], u["table"]["rows"], m["caption"], None, m["period_columns"], True)


def run(seed: int = 7) -> bool:
    ok = True
    first = ingest_financebench()
    bad = [r for r in first if r.status not in ("ingested", "unchanged")]
    print(f"[1] documents: {Counter(r.status for r in first)}")
    for r in bad:
        print(f"    FAIL {r.doc_name}: {r.status} {r.detail.get('error', '')}")
    ok &= not bad

    manifest = json.loads(MANIFEST.read_text())["files"]
    hashes = {r.doc_name: manifest[f"pdfs/{r.doc_name}.pdf"]["sha256"] for r in first}
    page_fail = []
    empty_heavy = []
    with session_factory()() as s:
        for r in first:
            doc = s.scalar(select(DocumentRow).where(DocumentRow.raw_hash == hashes[r.doc_name]))
            if doc is None:
                page_fail.append((r.doc_name, "no document row"))
                continue
            nos = s.scalars(
                select(PageRow.page_no)
                .where(PageRow.document_id == doc.id)
                .order_by(PageRow.page_no)
            ).all()
            if list(nos) != list(range(r.pages)) or r.detail.get("docling_pages") != r.pages:
                page_fail.append(
                    (
                        r.doc_name,
                        f"pdf={r.pages} rows={len(nos)} docling={r.detail.get('docling_pages')}",
                    )
                )
            empty = (
                s.scalar(
                    select(func.count()).where(
                        PageRow.document_id == doc.id, PageRow.text_clean == ""
                    )
                )
                or 0
            )
            if r.pages and empty / r.pages > 0.2:
                empty_heavy.append((r.doc_name, empty, r.pages))
        pages_by_doc = {r.doc_name: r.pages for r in first}
        missing_gold = [
            (q.id, e.doc_name, e.page)
            for q in load_questions()
            for e in q.evidence
            if not (0 <= e.page < pages_by_doc.get(e.doc_name, 0))
        ]
    print(
        f"[2] pages intact: {len(first) - len(page_fail)}/{len(first)} docs; gold pages missing: {len(missing_gold)}"
    )
    for f in page_fail[:20]:
        print(f"    FAIL {f}")
    for name, e, n in empty_heavy:
        print(f"    NOTE {name}: {e}/{n} pages empty after cleaning")
    ok &= not page_fail and not missing_gold

    rng = random.Random(seed)
    candidates = []
    ingested = {r.doc_name for r in first if r.status in ("ingested", "unchanged")}
    for name, h in sorted(hashes.items()):
        if name not in ingested:
            continue
        for u in load_units(h):
            if u["kind"] == "table" and not u.get("skip") and any(u["meta"]["columns"]):
                t = _table(u)
                parts = split_table(t, SPOT_TOKENS, n_tokens)
                if len(parts) > 1:
                    candidates.append((name, u, t, parts))
    sample = rng.sample(candidates, min(20, len(candidates)))
    fails = 0
    out = [
        f"# Table spot check ({len(sample)} of {len(candidates)} split tables, budget {SPOT_TOKENS} tokens)\n"
    ]
    for name, u, _t, parts in sample:
        header = parts[0].text.splitlines()[0]
        good = all(p.text.splitlines()[0] == header for p in parts) and header.strip("| ")
        fails += not good
        out.append(
            f"## {'PASS' if good else 'FAIL'} — {name} p.{u['page_no']} — {u['meta']['caption']}\n"
            f"scale={u['meta']['scale']} units={u['meta']['units']} periods={u['meta']['period_columns']}\n"
        )
        for p in parts:
            out.append(
                f"**part {p.part}/{p.n_parts}** (rows {p.row_start}–{p.row_end}, label={p.carried_label!r})\n\n{p.text}\n"
            )
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    (CHECK_DIR / "table_spotcheck.md").write_text("\n".join(out))
    print(
        f"[3] table spot check: {len(sample) - fails}/{len(sample)} pass "
        f"(sample in {CHECK_DIR / 'table_spotcheck.md'})"
    )
    ok &= fails == 0 and len(sample) == 20

    second = ingest_financebench()
    changed = [r.doc_name for r in second if r.status != "unchanged"]
    print(f"[4] re-run no-op: {len(second) - len(changed)}/{len(second)} unchanged")
    for c in changed[:20]:
        print(f"    FAIL changed on re-run: {c}")
    ok &= not changed

    q = sum(r.quarantined for r in first)
    print(f"    quarantined units: {q}")
    print("PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
