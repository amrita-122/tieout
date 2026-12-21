"""Find where a reported value is printed in a filing (evidence highlights).

Scans the document's table units (data/derived/units/<raw_hash>.jsonl; each has text
as a markdown table, page_no, Docling boxes and meta.scale) for a cell equal to the
value at the table's stated scale, within ±0.5 of the cell's last digit. Rows whose
label matches the concept's words rank first; then tables in Item 8 (the financial
statements); then earlier pages. Deterministic, no LLM.

The box is the table's box: Docling gives no per-cell boxes. No hit → None, and the
evidence view shows no highlight for that side. If no table has the value, prose
numbers are tried (`_locate_in_text`), e.g. a rounded "$0.9 billion" in a note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

LABEL_WORDS: dict[str, tuple[str, ...]] = {
    "Revenue": ("revenue", "net sales", "sales", "total net revenue"),
    "NetIncome": ("net income", "net earnings", "net (loss) income", "net income (loss)"),
    "OperatingIncome": ("operating income", "income from operations", "operating profit"),
    "TotalAssets": ("total assets",),
    "OperatingCashFlow": ("operating activities", "provided by operations", "from operations"),
    "EPSDiluted": ("diluted",),
    "EPSBasic": ("basic",),
    "StockholdersEquity": ("total equity", "shareholders", "stockholders", "shareowners"),
    "CashAndEquivalents": ("cash and cash equivalents", "cash and equivalents"),
    "GrossProfit": ("gross profit", "gross margin"),
    "CostOfRevenue": ("cost of sales", "cost of revenue", "cost of goods"),
    "TotalLiabilities": ("total liabilities",),
    "LongTermDebt": ("long-term debt",),
    "Inventory": ("inventor",),
    "Goodwill": ("goodwill",),
    "NetIncomeIncludingNCI": ("net income", "net earnings"),
    "PretaxIncome": ("before income taxes", "pretax", "pre-tax", "before taxes"),
    "IncomeTaxExpense": ("income tax", "provision for taxes"),
    "InterestExpense": ("interest expense", "interest"),
    "DepreciationAndAmortization": ("depreciation",),
    "ResearchAndDevelopment": ("research",),
    "SellingGeneralAndAdministrative": ("selling", "general and administrative"),
    "CapitalExpenditure": ("capital expenditure", "property", "plant and equipment"),
    "DividendsPaid": ("dividend",),
    "CurrentAssets": ("total current assets",),
    "CurrentLiabilities": ("total current liabilities",),
    "AccountsReceivable": ("receivable",),
    "AccountsPayable": ("payable",),
    "PropertyPlantEquipmentNet": ("property",),
    "LongTermDebtNoncurrent": ("long-term debt", "long term debt"),
    "SharesOutstanding": ("shares",),
}
# Municipal statements (unit CAD, stage 7): their own line wording ("Amortization",
# "Accumulated surplus"); kept apart so SEC matching is unchanged.
MUNICIPAL_LABEL_WORDS: dict[str, tuple[str, ...]] = {
    "Revenue": ("revenue",),
    "TotalExpenses": ("expense",),
    "AnnualSurplus": ("surplus",),
    "AccumulatedSurplus": ("accumulated surplus",),
    "TotalFinancialAssets": ("financial assets",),
    "NetFinancialAssets": ("net financial assets", "net debt"),
    "TangibleCapitalAssets": ("tangible capital assets",),
    "TangibleCapitalAssetAdditions": ("acquisition", "addition", "tangible capital"),
    "PropertyTaxation": ("taxation", "property tax"),
    "TaxationOwnPurposes": ("taxation",),
    "UserFees": ("user fee", "user charge", "fees"),
    "ConditionalGrants": ("grant", "government transfer"),
    "InvestmentIncome": ("investment", "interest"),
    "SalariesWagesBenefits": ("salaries", "wages"),
    "ContractedServices": ("contracted",),
    "InterestExpense": ("interest",),
    "DepreciationAndAmortization": ("amortization",),
    "TotalLiabilities": ("liabilities",),
    "CashAndEquivalents": ("cash",),
    "LongTermDebt": ("long-term", "long term", "debt"),
    "GeneralGovernmentExpenses": ("general government",),
    "ProtectionServicesExpenses": ("protection",),
    "TransportationServicesExpenses": ("transportation",),
    "EnvironmentalServicesExpenses": ("environmental",),
    "HealthServicesExpenses": ("health",),
    "SocialFamilyServicesExpenses": ("social", "family"),
    "SocialHousingExpenses": ("housing",),
    "RecreationCulturalExpenses": ("recreation",),
    "PlanningDevelopmentExpenses": ("planning",),
}
CURRENCIES = ("USD", "CAD")
_CELL = re.compile(r"^\(?-?\$?\s*\(?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\)?$")
_SCALES = (Decimal(10) ** 6, Decimal(10) ** 3, Decimal(1), Decimal(10) ** 9)


@dataclass(frozen=True)
class Located:
    page_no: int  # 0-based
    boxes: list[dict[str, Any]]
    row_label: str
    cell: str
    scale: Decimal
    label_match: bool
    uid: int | None = None
    approx: bool = False  # CAD only: matches FIR within rounding, not to the dollar (ADR 0070)


def parse_cell(cell: str) -> tuple[Decimal, int] | None:
    """Absolute value and number of decimals of a numeric cell, or None ('%' cells too)."""
    c = cell.strip().replace("$", "").replace(" ", "")
    if not c or "%" in c:
        return None
    m = _CELL.match(c)
    if not m:
        return None
    try:
        v = Decimal(m.group(1).replace(",", "") + (m.group(2) or ""))
    except InvalidOperation:
        return None
    return v, len(m.group(2)) - 1 if m.group(2) else 0


def _rows(markdown: str) -> list[list[str]]:
    out = []
    for line in markdown.splitlines():
        if not line.startswith("|") or set(line) <= set("|- :"):
            continue
        out.append([c.strip() for c in line.strip().strip("|").split("|")])
    return out


def _scales(unit: str, meta: dict[str, Any]) -> tuple[Decimal, ...]:
    if unit == "USD/shares":
        return (Decimal(1),)
    s = meta.get("scale")
    if s:
        return (Decimal(str(s)),)
    return _SCALES


def _in_item8(section_path: str | None) -> bool:
    return bool(section_path) and bool(re.search(r"item\s*8\b", section_path or "", re.I))


def locate(
    units: list[dict[str, Any]], value: Decimal, concept: str, unit: str = "USD"
) -> Located | None:
    """Best printed occurrence of `value` (base units) in the document's tables."""
    target = abs(value)
    if target == 0:
        return None
    words = (MUNICIPAL_LABEL_WORDS if unit == "CAD" else LABEL_WORDS).get(concept, ())
    best: tuple[tuple[int, int, int], Located] | None = None
    for u in units:
        if u.get("kind") != "table":
            continue
        meta = u.get("meta") or {}
        for scale in _scales(unit, meta):
            for row in _rows(u.get("text", "")):
                if not row:
                    continue
                label = row[0].lower()
                for cell in row[1:]:
                    parsed = parse_cell(cell)
                    if parsed is None:
                        continue
                    shown, dec = parsed
                    tol = Decimal("0.5") * Decimal(10) ** (-dec) * scale
                    if dec == 0 and shown < 10:
                        continue  # bare small integers are footnote marks, counts, etc.
                    if abs(shown * scale - target) > tol:
                        continue
                    lm = any(w in label for w in words)
                    if words and not lm:
                        continue  # an equal number on another line is not evidence
                    key = (int(lm), int(_in_item8(u.get("section_path"))), -int(u["page_no"]))
                    loc = Located(
                        page_no=int(u["page_no"]),
                        boxes=[b for b in u.get("boxes", []) if b.get("page_no") == u["page_no"]],
                        row_label=row[0],
                        cell=cell,
                        scale=scale,
                        label_match=lm,
                        uid=u.get("uid"),
                    )
                    if best is None or key > best[0]:
                        best = (key, loc)
    if best is not None:
        return best[1]
    hit = _locate_in_text(units, target, words, unit)
    if hit is None and unit == "CAD" and words:
        hit = _locate_approx(units, target, words)
    return hit


def fir_rounding(v: Decimal) -> Decimal:
    """Half a unit of the 4th significant figure, in dollars (at least $500): how far a
    printed statement figure may sit from the FIR value and still be the same number.
    The same precision as the municipal eval set's tie-out (evals/municipal.py)."""
    m = abs(v) / Decimal(1_000_000)
    decimals = max(0, 3 - m.adjusted()) if m else 0
    return max(Decimal(1).scaleb(-decimals) / 2 * Decimal(1_000_000), Decimal(500))


def _locate_approx(
    units: list[dict[str, Any]], target: Decimal, words: tuple[str, ...]
) -> Located | None:
    """ADR 0070, municipal statements only: FIR's exact value often differs from the
    printed thousands by more than rounding to the dollar (FIR adjustments). Accept a
    table cell on a line whose label names the concept and that equals the value to 4
    significant figures; the closest such cell wins, and the evidence says "approx"."""
    tol = fir_rounding(target)
    best: tuple[tuple[Decimal, int], Located] | None = None
    for u in units:
        if u.get("kind") != "table":
            continue
        meta = u.get("meta") or {}
        for scale in _scales("CAD", meta):
            for row in _rows(u.get("text", "")):
                if not row or not any(w in row[0].lower() for w in words):
                    continue
                for cell in row[1:]:
                    parsed = parse_cell(cell)
                    if parsed is None or (parsed[1] == 0 and parsed[0] < 10):
                        continue
                    gap = abs(parsed[0] * scale - target)
                    if gap > tol:
                        continue
                    key = (-gap, -int(u["page_no"]))
                    loc = Located(
                        page_no=int(u["page_no"]),
                        boxes=[b for b in u.get("boxes", []) if b.get("page_no") == u["page_no"]],
                        row_label=row[0],
                        cell=cell,
                        scale=scale,
                        label_match=True,
                        uid=u.get("uid"),
                        approx=True,
                    )
                    if best is None or key > best[0]:
                        best = (key, loc)
    return best[1] if best else None


def _locate_in_text(
    units: list[dict[str, Any]], target: Decimal, words: tuple[str, ...], unit: str
) -> Located | None:
    """Fallback: a number in prose ("$0.9 billion") equal to the value within its rounding.

    Only numbers written with a currency sign or scale word count for an amount (USD or
    CAD), so a bare count or year can never stand in for one.
    """
    from tieout.verify.numeric import parse_numbers

    best: tuple[tuple[int, int], Located] | None = None
    for u in units:
        if u.get("kind") not in ("text", "list_item"):
            continue
        text = u.get("text") or ""
        for w in parse_numbers(text):
            if w.percent or (unit in CURRENCIES and not (w.currency or w.scale != 1)):
                continue
            if abs(abs(w.value) - target) > w.tolerance:
                continue
            lm = any(x in text.lower() for x in words)
            if words and not lm:
                continue
            key = (int(lm), -int(u["page_no"]))
            loc = Located(
                page_no=int(u["page_no"]),
                boxes=[b for b in u.get("boxes", []) if b.get("page_no") == u["page_no"]],
                row_label=text[max(0, w.start - 80) : w.end + 20].strip(),
                cell=w.text,
                scale=w.scale,
                label_match=lm,
                uid=u.get("uid"),
            )
            if best is None or key > best[0]:
                best = (key, loc)
    return best[1] if best else None
