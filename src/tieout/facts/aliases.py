"""Concept alias map (BRIEF.md › Facts table): canonical concept -> XBRL tags, in order.

Hand-maintained and small. Tags change across years and companies (e.g. revenue is
`Revenues` for some filers and `RevenueFromContractWithCustomerExcludingAssessedTax`
for others), so `get_fact` tries the aliases in order and takes the first that has a
value for the requested period. Only totals belong here: companyfacts carries no
dimensional (segment) facts. Precision over recall: a tag that is close but not the
same measure (`Depreciation` for D&A, `CostsAndExpenses` for cost of revenue) is left
out, because a wrong alias would let the verifier "confirm" a wrong number.

Municipalities (stage 7, ADR 0065): a concept also lists its Ontario FIR data points
(`fir`, SLC codes, unit CAD). Concepts that exist only in municipal statements live in
`MUNICIPAL_CONCEPTS`, kept apart from `CONCEPTS` so the company prompts (router, chat
agent) stay byte-identical. `for_entity` picks the tags and unit for an entity type.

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
    fir: tuple[str, ...] = ()  # Ontario FIR SLC codes (municipalities, unit CAD)

    def for_entity(self, entity_type: str) -> tuple[tuple[str, ...], str]:
        """(tags in priority order, unit) to look up for a company or municipality."""
        if entity_type == "municipality":
            return self.fir, "CAD"
        return self.tags, self.unit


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
            fir=("slc.10X.L9910.C01.01",),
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
            fir=("slc.40X.L9910.C01.02",),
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
            fir=("slc.40X.L9910.C01.16",),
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
        Concept(
            "TotalLiabilities",
            "instant",
            "USD",
            (_G + "Liabilities",),
            fir=("slc.70X.L9940.C01.01",),
        ),
        Concept("CurrentLiabilities", "instant", "USD", (_G + "LiabilitiesCurrent",)),
        Concept(
            "CashAndEquivalents",
            "instant",
            "USD",
            (
                _G + "CashAndCashEquivalentsAtCarryingValue",
                _G + "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
            ),
            fir=("slc.70X.L0299.C01.01",),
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
            fir=("slc.70X.L2699.C01.01",),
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


def _m(name: str, kind: str, slc: str, note: str = "") -> Concept:
    return Concept(name, kind, "CAD", (), note, fir=(slc,))


# FIR line + column for function-level expenses: total expenses after adjustments.
_FN = "C01.11"

# Concepts reported only by municipalities (Ontario FIR; consolidated PSAB statements).
MUNICIPAL_CONCEPTS: dict[str, Concept] = {
    c.name: c
    for c in [
        _m("TotalExpenses", "duration", "slc.40X.L9910.C01.11", "after adjustments"),
        _m("AnnualSurplus", "duration", "slc.10X.L2099.C01.01", "revenues less expenses"),
        _m("AccumulatedSurplus", "instant", "slc.70X.L9970.C01.01"),
        _m("TotalFinancialAssets", "instant", "slc.70X.L9930.C01.01"),
        _m(
            "NetFinancialAssets",
            "instant",
            "slc.70X.L9945.C01.01",
            "financial assets less liabilities; negative = net debt",
        ),
        _m("TangibleCapitalAssets", "instant", "slc.70X.L6210.C01.01", "net book value"),
        _m("TangibleCapitalAssetAdditions", "duration", "slc.51A.L9910.C01.03"),
        _m("PropertyTaxation", "duration", "slc.10X.L9940.C01.01", "property taxation subtotal"),
        _m("TaxationOwnPurposes", "duration", "slc.10X.L0299.C01.01"),
        _m("UserFees", "duration", "slc.10X.L1299.C01.01", "user fees and service charges"),
        _m("ConditionalGrants", "duration", "slc.10X.L0899.C01.01"),
        _m("InvestmentIncome", "duration", "slc.10X.L1805.C01.01"),
        _m("SalariesWagesBenefits", "duration", "slc.40X.L9910.C01.01"),
        _m("ContractedServices", "duration", "slc.40X.L9910.C01.04"),
        _m("GeneralGovernmentExpenses", "duration", f"slc.40X.L0299.{_FN}"),
        _m("ProtectionServicesExpenses", "duration", f"slc.40X.L0499.{_FN}", "fire, police, ..."),
        _m("TransportationServicesExpenses", "duration", f"slc.40X.L0699.{_FN}"),
        _m("EnvironmentalServicesExpenses", "duration", f"slc.40X.L0899.{_FN}"),
        _m("HealthServicesExpenses", "duration", f"slc.40X.L1099.{_FN}"),
        _m("SocialFamilyServicesExpenses", "duration", f"slc.40X.L1299.{_FN}"),
        _m("SocialHousingExpenses", "duration", f"slc.40X.L1499.{_FN}"),
        _m("RecreationCulturalExpenses", "duration", f"slc.40X.L1699.{_FN}"),
        _m("PlanningDevelopmentExpenses", "duration", f"slc.40X.L1899.{_FN}"),
    ]
}

MUNICIPAL_SYNONYMS: dict[str, str] = {
    "total expenses": "TotalExpenses",
    "expenses": "TotalExpenses",
    "annual surplus": "AnnualSurplus",
    "surplus": "AnnualSurplus",
    "accumulated surplus": "AccumulatedSurplus",
    "total financial assets": "TotalFinancialAssets",
    "net financial assets": "NetFinancialAssets",
    "net debt": "NetFinancialAssets",
    "tangible capital assets": "TangibleCapitalAssets",
    "capital asset additions": "TangibleCapitalAssetAdditions",
    "property taxation": "PropertyTaxation",
    "property taxes": "PropertyTaxation",
    "taxation": "TaxationOwnPurposes",
    "user fees": "UserFees",
    "user fees and service charges": "UserFees",
    "conditional grants": "ConditionalGrants",
    "investment income": "InvestmentIncome",
    "salaries, wages and benefits": "SalariesWagesBenefits",
    "contracted services": "ContractedServices",
    "general government": "GeneralGovernmentExpenses",
    "protection services": "ProtectionServicesExpenses",
    "transportation services": "TransportationServicesExpenses",
    "environmental services": "EnvironmentalServicesExpenses",
    "health services": "HealthServicesExpenses",
    "social and family services": "SocialFamilyServicesExpenses",
    "social housing": "SocialHousingExpenses",
    "recreation and cultural services": "RecreationCulturalExpenses",
    "planning and development": "PlanningDevelopmentExpenses",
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


def all_concepts() -> dict[str, Concept]:
    return {**CONCEPTS, **MUNICIPAL_CONCEPTS}


def concepts_for(entity_type: str) -> tuple[str, ...]:
    """Concepts this kind of entity reports: for a municipality, those with a FIR tag."""
    if entity_type == "municipality":
        return tuple(n for n, c in all_concepts().items() if c.fir)
    return tuple(CONCEPTS)


def canonical(name: str) -> Concept | None:
    """A canonical concept from its name, a synonym, an XBRL tag (prefix optional) or a FIR SLC."""
    every = all_concepts()
    if name in every:
        return every[name]
    key = name.strip().lower()
    if key in SYNONYMS:
        return CONCEPTS[SYNONYMS[key]]
    if key in MUNICIPAL_SYNONYMS:
        return MUNICIPAL_CONCEPTS[MUNICIPAL_SYNONYMS[key]]
    for c in every.values():
        if name in c.tags or any(t.split(":", 1)[1].lower() == key for t in c.tags):
            return c
        if key in (t.lower() for t in c.fir):
            return c
    return None


def sync_aliases(s: Session) -> int:
    """Replace the xbrl and fir rows in `concept_aliases` with this map. Returns rows written."""
    s.execute(delete(ConceptAliasRow).where(ConceptAliasRow.source.in_(("xbrl", "fir"))))
    rows = [
        {
            "canonical": c.name,
            "alias": tag,
            "source": "xbrl",
            "note": f"priority {i}; {c.kind}; {c.unit}" + (f"; {c.note}" if c.note else ""),
        }
        for c in CONCEPTS.values()
        for i, tag in enumerate(c.tags)
    ] + [
        {
            "canonical": c.name,
            "alias": slc,
            "source": "fir",
            "note": f"priority {i}; {c.kind}; CAD" + (f"; {c.note}" if c.note else ""),
        }
        for c in all_concepts().values()
        for i, slc in enumerate(c.fir)
    ]
    s.execute(insert(ConceptAliasRow).values(rows))
    return len(rows)


def main() -> None:
    from tieout.db import session_factory

    with session_factory()() as s:
        n = sync_aliases(s)
        s.commit()
    print(f"concept_aliases: {n} xbrl + fir rows for {len(all_concepts())} concepts")


if __name__ == "__main__":
    main()
