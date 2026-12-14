"""Concept alias map (BRIEF.md › Facts table): canonical concept -> XBRL tags, in order.

Hand-maintained and small. Tags change across years and companies (e.g. revenue is
`Revenues` for some filers and `RevenueFromContractWithCustomerExcludingAssessedTax`
for others), so `get_fact` tries the aliases in order and takes the first that has a
value for the requested period. Only totals belong here: companyfacts carries no
dimensional (segment) facts. Precision over recall: a tag that is close but not the
same measure (`Depreciation` for D&A, `CostsAndExpenses` for cost of revenue) is left
out, because a wrong alias would let the verifier "confirm" a wrong number.

`sync_aliases` mirrors the map into the `concept_aliases` table so SQL users and the
UI see the same mapping.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tieout.db import ConceptAliasRow


@dataclass(frozen=True)
class Concept:
    name: str
    kind: str  # duration (flow over a period) | instant (balance at a date)
    unit: str  # USD | USD/shares | shares
    tags: tuple[str, ...]
    note: str = ""


_G = "us-gaap:"

CONCEPTS: dict[str, Concept] = {
    c.name: c
    for c in [
        Concept(
            "Revenue",
            "duration",
            "USD",
            (
                _G + "Revenues",
                _G + "RevenueFromContractWithCustomerExcludingAssessedTax",
                _G + "RevenueFromContractWithCustomerIncludingAssessedTax",
                _G + "RevenuesNetOfInterestExpense",
                _G + "RegulatedAndUnregulatedOperatingRevenue",
                _G + "SalesRevenueNet",
                _G + "SalesRevenueGoodsNet",
            ),
            "total revenue / net sales; banks report net of interest expense",
        ),
        Concept(
            "CostOfRevenue",
            "duration",
            "USD",
            (
                _G + "CostOfGoodsAndServicesSold",
                _G + "CostOfRevenue",
                _G + "CostOfGoodsSold",
                _G + "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
            ),
        ),
        Concept("GrossProfit", "duration", "USD", (_G + "GrossProfit",)),
        Concept("OperatingIncome", "duration", "USD", (_G + "OperatingIncomeLoss",)),
        Concept(
            "PretaxIncome",
            "duration",
            "USD",
            (
                _G
                + "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                _G
                + "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
            ),
        ),
        Concept("IncomeTaxExpense", "duration", "USD", (_G + "IncomeTaxExpenseBenefit",)),
        Concept(
            "NetIncome",
            "duration",
            "USD",
            (_G + "NetIncomeLoss", _G + "NetIncomeLossAvailableToCommonStockholdersBasic"),
            "attributable to the parent",
        ),
        Concept("NetIncomeIncludingNCI", "duration", "USD", (_G + "ProfitLoss",)),
        Concept(
            "InterestExpense",
            "duration",
            "USD",
            (
                _G + "InterestExpense",
                _G + "InterestExpenseNonoperating",
                _G + "InterestExpenseDebt",
            ),
        ),
        Concept(
            "DepreciationAndAmortization",
            "duration",
            "USD",
            (
                _G + "DepreciationDepletionAndAmortization",
                _G + "DepreciationAndAmortization",
                _G + "DepreciationAmortizationAndAccretionNet",
            ),
        ),
        Concept(
            "ResearchAndDevelopment", "duration", "USD", (_G + "ResearchAndDevelopmentExpense",)
        ),
        Concept(
            "SellingGeneralAndAdministrative",
            "duration",
            "USD",
            (_G + "SellingGeneralAndAdministrativeExpense",),
        ),
        Concept("EPSBasic", "duration", "USD/shares", (_G + "EarningsPerShareBasic",)),
        Concept("EPSDiluted", "duration", "USD/shares", (_G + "EarningsPerShareDiluted",)),
        Concept(
            "OperatingCashFlow",
            "duration",
            "USD",
            (
                _G + "NetCashProvidedByUsedInOperatingActivities",
                _G + "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
            ),
        ),
        Concept(
            "CapitalExpenditure",
            "duration",
            "USD",
            (
                _G + "PaymentsToAcquirePropertyPlantAndEquipment",
                _G + "PaymentsToAcquireProductiveAssets",
            ),
            "reported as a positive payment",
        ),
        Concept(
            "DividendsPaid",
            "duration",
            "USD",
            (_G + "PaymentsOfDividendsCommonStock", _G + "PaymentsOfDividends"),
        ),
        Concept("TotalAssets", "instant", "USD", (_G + "Assets",)),
        Concept("CurrentAssets", "instant", "USD", (_G + "AssetsCurrent",)),
        Concept("TotalLiabilities", "instant", "USD", (_G + "Liabilities",)),
        Concept("CurrentLiabilities", "instant", "USD", (_G + "LiabilitiesCurrent",)),
        Concept(
            "CashAndEquivalents",
            "instant",
            "USD",
            (
                _G + "CashAndCashEquivalentsAtCarryingValue",
                _G + "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
            ),
        ),
        Concept(
            "Inventory",
            "instant",
            "USD",
            (
                _G + "InventoryNet",
                _G + "InventoryFinishedGoodsNetOfReserves",
                _G + "InventoryFinishedGoods",
                _G + "InventoryNetOfAllowancesCustomerAdvancesAndProgressBillings",
            ),
            "Boeing reports inventory net of advances and progress billings",
        ),
        Concept("AccountsReceivable", "instant", "USD", (_G + "AccountsReceivableNetCurrent",)),
        Concept("AccountsPayable", "instant", "USD", (_G + "AccountsPayableCurrent",)),
        Concept(
            "PropertyPlantEquipmentNet", "instant", "USD", (_G + "PropertyPlantAndEquipmentNet",)
        ),
        Concept("Goodwill", "instant", "USD", (_G + "Goodwill",)),
        Concept(
            "LongTermDebt",
            "instant",
            "USD",
            (_G + "LongTermDebt", _G + "LongTermDebtAndCapitalLeaseObligations"),
            "total, current portion included",
        ),
        Concept(
            "LongTermDebtNoncurrent",
            "instant",
            "USD",
            (
                _G + "LongTermDebtNoncurrent",
                _G + "LongTermDebtAndCapitalLeaseObligationsNoncurrent",
            ),
        ),
        Concept(
            "StockholdersEquity",
            "instant",
            "USD",
            (
                _G + "StockholdersEquity",
                _G + "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
            ),
        ),
        Concept(
            "SharesOutstanding",
            "instant",
            "shares",
            (_G + "CommonStockSharesOutstanding", "dei:EntityCommonStockSharesOutstanding"),
        ),
    ]
}

# Lower-cased spellings a question or claim might use -> canonical name.
SYNONYMS: dict[str, str] = {
    "revenue": "Revenue",
    "revenues": "Revenue",
    "net sales": "Revenue",
    "sales": "Revenue",
    "total revenue": "Revenue",
    "net revenue": "Revenue",
    "cost of goods sold": "CostOfRevenue",
    "cogs": "CostOfRevenue",
    "cost of sales": "CostOfRevenue",
    "cost of revenue": "CostOfRevenue",
    "gross profit": "GrossProfit",
    "operating income": "OperatingIncome",
    "operating profit": "OperatingIncome",
    "income before taxes": "PretaxIncome",
    "pretax income": "PretaxIncome",
    "income tax expense": "IncomeTaxExpense",
    "net income": "NetIncome",
    "net earnings": "NetIncome",
    "interest expense": "InterestExpense",
    "depreciation and amortization": "DepreciationAndAmortization",
    "d&a": "DepreciationAndAmortization",
    "research and development": "ResearchAndDevelopment",
    "r&d": "ResearchAndDevelopment",
    "sg&a": "SellingGeneralAndAdministrative",
    "eps": "EPSDiluted",
    "diluted eps": "EPSDiluted",
    "basic eps": "EPSBasic",
    "operating cash flow": "OperatingCashFlow",
    "cash from operations": "OperatingCashFlow",
    "capital expenditure": "CapitalExpenditure",
    "capital expenditures": "CapitalExpenditure",
    "capex": "CapitalExpenditure",
    "dividends paid": "DividendsPaid",
    "total assets": "TotalAssets",
    "current assets": "CurrentAssets",
    "total current assets": "CurrentAssets",
    "total liabilities": "TotalLiabilities",
    "current liabilities": "CurrentLiabilities",
    "total current liabilities": "CurrentLiabilities",
    "cash and cash equivalents": "CashAndEquivalents",
    "inventory": "Inventory",
    "inventories": "Inventory",
    "accounts receivable": "AccountsReceivable",
    "accounts payable": "AccountsPayable",
    "pp&e": "PropertyPlantEquipmentNet",
    "net pp&e": "PropertyPlantEquipmentNet",
    "property, plant and equipment": "PropertyPlantEquipmentNet",
    "goodwill": "Goodwill",
    "long-term debt": "LongTermDebt",
    "total debt": "LongTermDebt",
    "shareholders' equity": "StockholdersEquity",
    "stockholders' equity": "StockholdersEquity",
    "total equity": "StockholdersEquity",
    "shares outstanding": "SharesOutstanding",
}


def canonical(name: str) -> Concept | None:
    """A canonical concept from its name, a synonym, or one of its XBRL tags (prefix optional)."""
    if name in CONCEPTS:
        return CONCEPTS[name]
    key = name.strip().lower()
    if key in SYNONYMS:
        return CONCEPTS[SYNONYMS[key]]
    for c in CONCEPTS.values():
        if name in c.tags or any(t.split(":", 1)[1].lower() == key for t in c.tags):
            return c
    return None


def sync_aliases(s: Session) -> int:
    """Replace the xbrl rows in `concept_aliases` with this map. Returns rows written."""
    s.execute(delete(ConceptAliasRow).where(ConceptAliasRow.source == "xbrl"))
    rows = [
        {
            "canonical": c.name,
            "alias": tag,
            "source": "xbrl",
            "note": f"priority {i}; {c.kind}; {c.unit}" + (f"; {c.note}" if c.note else ""),
        }
        for c in CONCEPTS.values()
        for i, tag in enumerate(c.tags)
    ]
    s.execute(insert(ConceptAliasRow).values(rows))
    return len(rows)


def main() -> None:
    from tieout.db import session_factory

    with session_factory()() as s:
        n = sync_aliases(s)
        s.commit()
    print(f"concept_aliases: {n} xbrl rows for {len(CONCEPTS)} concepts")


if __name__ == "__main__":
    main()
