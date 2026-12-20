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
the same number is printed in that city's audited statements for that year or the next
year's comparative column (thousands or dollars, either rounding, parentheses for
negatives). FIR and the statements can group lines differently; a value the documents
do not show is not a fair question. The pages it was found on are kept as provenance,
not as gold pages (ADR 0066: page metrics use narrative questions only). The check
reads only FIR and the documents, never system output.

Sampling is deterministic (seed) and balanced per municipality.
"""

from __future__ import annotations

import argparse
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
SPLIT_FILE = MUNI_DIR / "split.json"
SEED = 20261220
PER_MUNICIPALITY = {"value": 8, "yoy": 4, "ratio": 3}  # 15 x 4 = 60 (ADR 0066)

# concept -> wording in a question ("what were {city}'s {label} ...")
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
}
YOY_CONCEPTS = ("Revenue", "TotalExpenses", "PropertyTaxation", "UserFees", "TangibleCapitalAssets")
# (part, whole, wording with {city})
RATIOS: tuple[tuple[str, str, str], ...] = (
    ("PropertyTaxation", "Revenue", "of the {city}'s total revenues came from property taxation"),
    (
        "UserFees",
        "Revenue",
        "of the {city}'s total revenues came from user fees and service charges",
    ),
    (
        "ProtectionServicesExpenses",
        "TotalExpenses",
        "of the {city}'s total expenses went to protection services",
    ),
    (
        "TransportationServicesExpenses",
        "TotalExpenses",
        "of the {city}'s total expenses went to transportation services",
    ),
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


def printed_forms(v: Decimal) -> list[str]:
    """How a statement may print `v`: thousands (either rounding) or whole dollars."""
    a = abs(v)
    th = {int((a / 1000).to_integral_value(rounding=ROUND_HALF_UP)), int(a // 1000)}
    out = [f"{t:,}" for t in th if t >= 100] + [f"{int(a):,}"]
    return out


def _page_has(text: str, form: str, negative: bool) -> bool:
    n = re.escape(form)
    if negative:
        pat = rf"\(\s*\$?\s*{n}\s*\)|-\s*\$?\s*{n}(?![\d,])"
        return re.search(rf"(?<![\d,]){pat}", text) is not None
    return re.search(rf"(?<![\d,.]){n}(?![\d,]|\.\d)", text) is not None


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
    forms = printed_forms(v)
    hits = []
    for doc_id, title in docs:
        for page_no, text in s.execute(
            select(PageRow.page_no, PageRow.text_clean).where(PageRow.document_id == doc_id)
        ):
            if any(_page_has(text, f, v < 0) for f in forms):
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
                question=(
                    f"According to its audited consolidated financial statements, what were the "
                    f"{entity}'s {VALUE_CONCEPTS[concept]} for {y}?"
                    if "year end" not in VALUE_CONCEPTS[concept]
                    else f"According to its audited consolidated financial statements, what was the "
                    f"{entity}'s {VALUE_CONCEPTS[concept]} {y}?"
                ),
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
                        f"By what percentage did the {entity}'s {label} change from {y - 1} to "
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
                        f"In {y}, what percentage {wording.format(city=entity)}, "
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
    """PER_MUNICIPALITY items per template; value items spread over concepts and years."""
    picked: list[Item] = []
    for template, n in PER_MUNICIPALITY.items():
        items = sorted(pool.get(template, []), key=lambda i: i.id)
        rng.shuffle(items)
        if template == "value":  # at most one question per concept
            seen: set[str] = set()
            uniq = []
            for it in items:
                c = it.facts[0]["concept"]
                if c not in seen:
                    seen.add(c)
                    uniq.append(it)
            items = uniq
        picked += items[:n]
    return picked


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
    SPLIT_FILE.write_bytes(split_bytes(make_split(load_questions())))
    return file_sha256(SPLIT_FILE)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Generate the municipal numeric questions from FIR.")
    ap.add_argument("cmd", choices=["numeric", "split"])
    ap.add_argument("--write", action="store_true", help="write evals/municipal/numeric.jsonl")
    a = ap.parse_args(argv)
    if a.cmd == "split":
        print(f"split sha256 {write_split()}")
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
