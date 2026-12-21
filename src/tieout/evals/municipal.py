"""Municipal eval set (stage 7; ADRs 0063, 0066): numeric questions generated from FIR.

Three templates, all over audited actuals (never budgets):
- value:  one FIR value for one year;
- yoy:    percentage change between two consecutive years;
- ratio:  one value as a share of another in the same year.
Gold numbers come from FIR (`get_fact`); derived golds are computed with `calculator`
(code, no LLM). Amounts are written in millions to 4 significant figures, so an answer
quoted in dollars, thousands (as the statements print them) or millions can match
(METRICS.md numeric-match rule, unchanged); percentages to one decimal.

Tie-out (answerability, like FinanceBench's usable check): a FIR value is used only if
that city's audited statements for that year (or the next year's comparative column)
print a number equal to it within the gold's own precision (half a unit of the last
digit of the 4-significant-figure gold, as thousands or dollars; sign checked). FIR is
filed separately from the statements, so small differences (a few $k) are common and
fine at that precision; FIR also groups many lines differently (user fees, functional
expenses), and a value the documents do not show is not a fair question. The pages it was found on are kept as provenance,
not as gold pages (ADR 0066: page metrics use narrative questions only). The check
reads only FIR and the documents, never system output.

Sampling is deterministic (seed) and balanced per municipality.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.config import EVALS_DIR
from tieout.db import DocumentRow, EntityRow, PageRow, session_factory
from tieout.evals.financebench import Evidence, Question
from tieout.facts.fir import MUNICIPALITIES, YEARS
from tieout.facts.tools import calculator, get_fact

MUNI_DIR = EVALS_DIR / "municipal"
NUMERIC_FILE = MUNI_DIR / "numeric.jsonl"
NARRATIVE_FILE = MUNI_DIR / "narrative.jsonl"  # drafts by Claude, approved by the user (ADR 0063)
NARRATIVE_SHEET = MUNI_DIR / "narrative_sheet.csv"  # the drafts, reviewed on /label
SPLIT_FILE = MUNI_DIR / "split.json"
SEED = 20261220
PER_MUNICIPALITY = {"value": 8, "yoy": 4, "ratio": 3}  # 15 x 4 = 60 (ADR 0066)

# concept -> wording in a question; "at year end" marks a balance (asked "as at Dec 31")
VALUE_CONCEPTS: dict[str, str] = {
    "Revenue": "total revenues",
    "TotalExpenses": "total expenses",
    "AnnualSurplus": "annual surplus",
    "AccumulatedSurplus": "accumulated surplus at year end",
    "NetFinancialAssets": "net financial assets (or net debt) at year end",
    "TangibleCapitalAssets": "net book value of tangible capital assets at year end",
    "CashAndEquivalents": "cash and cash equivalents at year end",
    "TotalLiabilities": "total liabilities at year end",
    "LongTermDebt": "long-term debt at year end",
    "UserFees": "revenue from user fees and service charges",
    "PropertyTaxation": "property taxation revenue",
    "ProtectionServicesExpenses": "expenses for protection services",
    "TransportationServicesExpenses": "expenses for transportation services",
    "RecreationCulturalExpenses": "expenses for recreation and cultural services",
    "SalariesWagesBenefits": "salaries, wages and employee benefits expense",
    "DepreciationAndAmortization": "amortization expense",
    "ContractedServices": "contracted services expense",
    "InterestExpense": "interest expense on long-term debt",
    "TotalFinancialAssets": "total financial assets at year end",
}
YOY_CONCEPTS = (
    "Revenue",
    "TotalExpenses",
    "AccumulatedSurplus",
    "TangibleCapitalAssets",
    "CashAndEquivalents",
    "LongTermDebt",
    "SalariesWagesBenefits",
    "PropertyTaxation",
    "UserFees",
)
# (part, whole, wording with {city})
RATIOS: tuple[tuple[str, str, str], ...] = (
    ("PropertyTaxation", "Revenue", "of {city} total revenues came from property taxation"),
    (
        "UserFees",
        "Revenue",
        "of {city} total revenues came from user fees and service charges",
    ),
    (
        "ProtectionServicesExpenses",
        "TotalExpenses",
        "of {city} total expenses went to protection services",
    ),
    (
        "TransportationServicesExpenses",
        "TotalExpenses",
        "of {city} total expenses went to transportation services",
    ),
    ("AnnualSurplus", "Revenue", "of {city} total revenues was its annual surplus"),
    (
        "SalariesWagesBenefits",
        "TotalExpenses",
        "of {city} total expenses was salaries, wages and employee benefits",
    ),
    (
        "DepreciationAndAmortization",
        "TotalExpenses",
        "of {city} total expenses was amortization",
    ),
    ("LongTermDebt", "TotalLiabilities", "of {city} total liabilities was long-term debt"),
)


@dataclass
class Item:
    id: str
    entity: str
    template: str  # value | yoy | ratio
    question: str
    answer: str
    gold_value: str  # exact, unrounded (dollars or percent)
    formula: str | None
    facts: list[dict[str, Any]] = field(default_factory=list)  # FIR provenance
    found_on: list[list[Any]] = field(default_factory=list)  # [doc title, 0-based page]


def money(v: Decimal) -> str:
    """$ millions, 4 significant figures: 331621952 -> '$331.6 million'."""
    m = abs(v) / Decimal(1_000_000)
    decimals = max(0, 3 - m.adjusted()) if m else 0
    q = m.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return f"{'-' if v < 0 else ''}${q:,} million"


def pct(v: Decimal) -> str:
    return f"{v.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def gold_tolerance(v: Decimal) -> Decimal:
    """Half a unit of the last digit `money(v)` shows, in dollars (the scoring precision)."""
    m = abs(v) / Decimal(1_000_000)
    decimals = max(0, 3 - m.adjusted()) if m else 0
    return Decimal(1).scaleb(-decimals) / 2 * Decimal(1_000_000)


_NUM = re.compile(r"(?<![\w.,])(\(?)\s*(-?)\s*\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?![\d.,]\d)\s*(\)?)")


def page_numbers(text: str) -> list[tuple[Decimal, bool]]:
    """(absolute value, negative?) of every integer printed on a page."""
    out = []
    for m in _NUM.finditer(text):
        neg = bool(m.group(2)) or (bool(m.group(1)) and bool(m.group(4)))
        out.append((Decimal(m.group(3).replace(",", "")), neg))
    return out


def supports(text: str, v: Decimal) -> bool:
    """Does the page print `v` (as thousands or dollars) within the gold's precision?"""
    tol = gold_tolerance(v)
    for n, neg in page_numbers(text):
        if neg != (v < 0) or n < 100:
            continue
        if any(abs(n * f - abs(v)) <= tol for f in (1000, 1)):
            return True
    return False


def tie_out(s: Session, entity: str, year: int, v: Decimal) -> list[list[Any]]:
    """Pages of the year's (or next year's) audited statements that print `v`."""
    ent = s.scalar(select(EntityRow).where(EntityRow.name == entity))
    if ent is None:
        return []
    docs = s.execute(
        select(DocumentRow.id, DocumentRow.title).where(
            DocumentRow.entity_id == ent.id,
            DocumentRow.doc_type == "FS",
            DocumentRow.status == "active",
            DocumentRow.fiscal_period.in_((f"FY{year}", f"FY{year + 1}")),
        )
    ).all()
    hits = []
    for doc_id, title in docs:
        for page_no, text in s.execute(
            select(PageRow.page_no, PageRow.text_clean).where(PageRow.document_id == doc_id)
        ):
            if supports(text, v):
                hits.append([title, page_no])
    return sorted(hits)


def _fact(
    s: Session, entity: str, concept: str, year: int
) -> tuple[Decimal, dict[str, Any]] | None:
    r = get_fact(s, entity, concept, f"FY{year}")
    if r.status != "found" or r.value is None or r.provenance is None:
        return None
    prov = {
        "concept": concept,
        "year": year,
        "value": str(r.value),
        "accession_no": r.provenance.accession_no,
        "source_ref": r.provenance.source_ref,
    }
    return Decimal(r.value), prov


def possessive(entity: str) -> str:
    """'the City of Burlington's', 'the City of Niagara Falls''."""
    return f"the {entity}'" if entity.endswith("s") else f"the {entity}'s"


def value_question(entity: str, concept: str, year: int) -> str:
    label = VALUE_CONCEPTS[concept]
    lead = "According to its audited consolidated financial statements"
    if label.endswith(" at year end"):
        item = label.removesuffix(" at year end")
        return f"{lead}, what was {possessive(entity)} {item} as at December 31, {year}?"
    verb = "were" if label.endswith("revenues") else "was"
    return f"{lead}, what {verb} {possessive(entity)} {label} for {year}?"


def _merge(a: list[list[Any]], b: list[list[Any]]) -> list[list[Any]]:
    return [list(t) for t in sorted({tuple(x) for x in a + b})]


def _short(entity: str) -> str:
    return re.sub(r"[^A-Z]", "", entity.upper().replace("CITY OF ", "").replace("TOWN OF ", ""))


def candidates(s: Session, entity: str) -> dict[str, list[Item]]:
    """Every tied-out question for one municipality, by template."""
    out: dict[str, list[Item]] = defaultdict(list)
    tied: dict[tuple[str, int], tuple[Decimal, dict[str, Any], list[list[Any]]]] = {}
    for concept in {*VALUE_CONCEPTS, *YOY_CONCEPTS, *(c for r in RATIOS for c in r[:2])}:
        for y in YEARS:
            f = _fact(s, entity, concept, y)
            if f is None:
                continue
            pages = tie_out(s, entity, y, f[0])
            if pages:
                tied[(concept, y)] = (f[0], f[1], pages)
    short = _short(entity)
    for (concept, y), (v, prov, pages) in sorted(tied.items()):
        if concept not in VALUE_CONCEPTS:
            continue
        out["value"].append(
            Item(
                id=f"muni_{short}_{y}_{concept}",
                entity=entity,
                template="value",
                question=value_question(entity, concept, y),
                answer=money(v),
                gold_value=str(v),
                formula=None,
                facts=[prov],
                found_on=pages,
            )
        )
    for concept in YOY_CONCEPTS:
        for y in YEARS[1:]:
            a, b = tied.get((concept, y - 1)), tied.get((concept, y))
            if a is None or b is None or a[0] == 0:
                continue
            calc = calculator("(new - old) / old * 100", {"new": b[0], "old": a[0]})
            label = VALUE_CONCEPTS[concept].replace(" at year end", "")
            out["yoy"].append(
                Item(
                    id=f"muni_{short}_{y}_{concept}_yoy",
                    entity=entity,
                    template="yoy",
                    question=(
                        f"By what percentage did {possessive(entity)} {label} change from {y - 1} to "
                        f"{y}, according to its audited consolidated financial statements?"
                    ),
                    answer=pct(calc.result),
                    gold_value=str(calc.result),
                    formula=calc.formula,
                    facts=[a[1], b[1]],
                    found_on=_merge(a[2], b[2]),
                )
            )
    for part, whole, wording in RATIOS:
        for y in YEARS:
            p, w = tied.get((part, y)), tied.get((whole, y))
            if p is None or w is None or w[0] == 0:
                continue
            calc = calculator("part / whole * 100", {"part": p[0], "whole": w[0]})
            out["ratio"].append(
                Item(
                    id=f"muni_{short}_{y}_{part}_share",
                    entity=entity,
                    template="ratio",
                    question=(
                        f"In {y}, what percentage {wording.format(city=possessive(entity))}, "
                        f"according to its audited consolidated financial statements?"
                    ),
                    answer=pct(calc.result),
                    gold_value=str(calc.result),
                    formula=calc.formula,
                    facts=[p[1], w[1]],
                    found_on=_merge(p[2], w[2]),
                )
            )
    return out


def sample(pool: dict[str, list[Item]], rng: random.Random) -> list[Item]:
    """PER_MUNICIPALITY items per template (value items: one per concept). A template
    whose pool is short is topped up with further value items, so every municipality
    gets the same number of questions."""
    picked: list[Item] = []
    spare: list[Item] = []
    for template, n in PER_MUNICIPALITY.items():
        items = sorted(pool.get(template, []), key=lambda i: i.id)
        rng.shuffle(items)
        if template == "value":
            seen: set[str] = set()
            uniq: list[Item] = []
            rest: list[Item] = []
            for it in items:
                c = it.facts[0]["concept"]
                (rest if c in seen else uniq).append(it)
                seen.add(c)
            items = uniq
            spare = uniq[n:] + rest
        picked += items[:n]
    short = sum(PER_MUNICIPALITY.values()) - len(picked)
    return picked + spare[: max(short, 0)]


def build(s: Session, seed: int = SEED) -> tuple[list[Item], dict[str, dict[str, int]]]:
    rng = random.Random(seed)
    items: list[Item] = []
    pool_sizes: dict[str, dict[str, int]] = {}
    for entity in MUNICIPALITIES:
        pool = candidates(s, entity)
        pool_sizes[entity] = {k: len(v) for k, v in pool.items()}
        items += sample(pool, rng)
    return sorted(items, key=lambda i: i.id), pool_sizes


def write_numeric(items: list[Item], path: Path = NUMERIC_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(asdict(i), sort_keys=True) + "\n" for i in items))


def all_fir_concepts() -> list[str]:
    from tieout.facts.aliases import all_concepts

    return sorted(c.name for c in all_concepts().values() if c.fir)


def tieout_report(s: Session) -> str:
    """Markdown: does each FIR value appear in the audited statements? (city x concept x year)"""
    rows = []
    hits = total = 0
    per_concept: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for concept in all_fir_concepts():
        cells = []
        for entity in MUNICIPALITIES:
            marks = ""
            for y in YEARS:
                f = _fact(s, entity, concept, y)
                if f is None:
                    marks += "·"
                    continue
                ok = bool(tie_out(s, entity, y, f[0]))
                marks += "✓" if ok else "✗"
                hits += ok
                total += 1
                per_concept[concept][0] += ok
                per_concept[concept][1] += 1
            cells.append(marks)
        h, t = per_concept[concept]
        rows.append(f"| {concept} | " + " | ".join(cells) + f" | {h}/{t} |")
    head = (
        "| Concept | " + " | ".join(_short(e).title() for e in MUNICIPALITIES) + " | Tied |\n"
        "| --- | " + " | ".join("---" for _ in MUNICIPALITIES) + " | --- |"
    )
    return (
        f"FIR values printed in the audited statements: **{hits}/{total}** "
        f"({hits / total:.0%}). Marks per city: {', '.join(map(str, YEARS))}; "
        "✓ printed, ✗ not printed, · not reported in FIR.\n\n" + head + "\n" + "\n".join(rows)
    )


# ---------------------------------------------------------------- harness


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def load_questions() -> list[Question]:
    """Numeric items + approved narrative items as harness Questions.

    Numeric items carry no gold pages (ADR 0066), so page metrics skip them.
    """
    out = []
    for r in _read_jsonl(NUMERIC_FILE):
        year = max(f["year"] for f in r["facts"])
        out.append(
            Question(
                id=r["id"],
                company=r["entity"],
                doc_name=f"{_short(r['entity'])}_{year}_FS",
                question_type=f"numeric-{r['template']}",
                question_reasoning=None,
                question=r["question"],
                answer=r["answer"],
                justification=r.get("formula"),
                evidence=(),
            )
        )
    for r in _read_jsonl(NARRATIVE_FILE):
        if r.get("status") != "approved":
            continue
        ev = tuple(Evidence(doc, int(page), "", "") for doc, page in r["evidence"])
        out.append(
            Question(
                id=r["id"],
                company=r["entity"],
                doc_name=ev[0].doc_name,
                question_type="narrative",
                question_reasoning=None,
                question=r["question"],
                answer=r["answer"],
                justification=r.get("justification"),
                evidence=ev,
            )
        )
    return sorted(out, key=lambda q: q.id)


def narrative_from_sheet(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Reviewed sheet rows -> narrative items. Sheet pages are 1-based PDF pages (what the
    reviewer sees); evidence pages are 0-based like FinanceBench's. An 'edit' keeps the
    draft for any field left blank. Rejected and unreviewed rows are left out."""
    out = []
    for r in rows:
        d = r["decision"].strip()
        if d not in ("approve", "edit"):
            continue
        page = int(r["page_final"] or r["pdf_page"])
        ev = [[r["doc_title"], page - 1]]
        for ref in filter(None, r.get("more_pages", "").split(";")):
            doc, _, pg = ref.strip().rpartition(":")
            ev.append([doc, int(pg) - 1])
        out.append(
            {
                "id": r["id"],
                "entity": r["entity"],
                "source": r["source"],
                "question": r["question_final"] or r["question"],
                "answer": r["answer_final"] or r["draft_answer"],
                "evidence": ev,
                "status": "approved",
                "review": "edited" if d == "edit" else "approved as drafted",
                "note": r["note"],
            }
        )
    return out


def write_narrative() -> int:
    """Freeze the reviewed sheet into narrative.jsonl; refuses while rows are unreviewed
    and once written (the split depends on it)."""
    rows = list(csv.DictReader(NARRATIVE_SHEET.open(newline="")))
    open_ = [r["id"] for r in rows if r["decision"].strip() not in ("approve", "edit", "reject")]
    if open_:
        raise SystemExit(f"{len(open_)} rows not reviewed yet, e.g. {open_[:3]}")
    if NARRATIVE_FILE.exists():
        raise SystemExit(f"{NARRATIVE_FILE} exists; the narrative set is fixed once written")
    items = narrative_from_sheet(rows)
    NARRATIVE_FILE.write_text("".join(json.dumps(i, sort_keys=True) + "\n" for i in items))
    return len(items)


def make_split(questions: list[Question], seed: int = SEED) -> dict[str, list[str]]:
    """50/50, stratified by question type x municipality (ADR 0066)."""
    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for q in questions:
        strata[(q.question_type, q.company)].append(q.id)
    rng = random.Random(seed)
    dev: list[str] = []
    test: list[str] = []
    carry = 0  # alternate the odd item between dev and test across strata
    for key in sorted(strata):
        ids = sorted(strata[key])
        rng.shuffle(ids)
        n_dev = len(ids) // 2 + (len(ids) % 2 if carry == 0 else 0)
        carry ^= len(ids) % 2
        dev += ids[:n_dev]
        test += ids[n_dev:]
    return {"dev": sorted(dev), "test": sorted(test)}


def write_split() -> str:
    """Write the split once; refuses to overwrite (locked like ADR 0013)."""
    from tieout.evals.split import file_sha256, split_bytes

    if SPLIT_FILE.exists():
        raise SystemExit(f"{SPLIT_FILE} exists; the municipal split is locked.")
    if not NARRATIVE_FILE.exists():
        raise SystemExit("write the reviewed narrative set first (narrative --write)")
    SPLIT_FILE.write_bytes(split_bytes(make_split(load_questions())))
    return file_sha256(SPLIT_FILE)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Build the municipal eval set (ADR 0066).")
    ap.add_argument("cmd", choices=["numeric", "narrative", "split", "tieout"])
    ap.add_argument("--write", action="store_true", help="write numeric.jsonl / narrative.jsonl")
    a = ap.parse_args(argv)
    if a.cmd == "narrative":
        rows = list(csv.DictReader(NARRATIVE_SHEET.open(newline="")))
        done = sum(r["decision"].strip() in ("approve", "edit", "reject") for r in rows)
        print(f"{done}/{len(rows)} reviewed; {len(narrative_from_sheet(rows))} kept so far")
        if a.write:
            print(f"wrote {write_narrative()} narrative questions to {NARRATIVE_FILE}")
        return
    if a.cmd == "split":
        print(f"split sha256 {write_split()}")
        return
    if a.cmd == "tieout":
        with session_factory()() as s:
            print(tieout_report(s))
        return
    with session_factory()() as s:
        items, pools = build(s)
    print(json.dumps(pools, indent=2))
    print(f"{len(items)} questions")
    if a.write:
        if NUMERIC_FILE.exists():
            raise SystemExit(f"{NUMERIC_FILE} exists; the set is fixed once written.")
        write_numeric(items)
        print(f"wrote {NUMERIC_FILE}")


if __name__ == "__main__":
    main()
