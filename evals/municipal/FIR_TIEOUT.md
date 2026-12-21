# FIR vs audited statements (stage 7)

Generated 2026-12-20 by `uv run python -m tieout.evals.municipal tieout` (FIR 2022–2024, the 12 audited statements in `sources.yaml`). A FIR value counts as printed when a number on a page of that year's statements (or the next year's comparative column) equals it within the numeric gold's precision (half a unit of the last of 4 significant figures, as thousands or dollars; sign checked). Only tied values become numeric questions (ADR 0066).

Reading: statement totals (accumulated surplus, tangible capital assets, amortization, net financial assets, surplus, revenue, expenses, liabilities) mostly tie; FIR's functional expense lines, taxation and user fees mostly do not, because FIR allocates and groups them differently from the audited statements. St. Catharines' revenue and expense totals never tie.

FIR values printed in the audited statements: **166/333** (50%). Marks per city: 2022, 2023, 2024; ✓ printed, ✗ not printed, · not reported in FIR.

| Concept | Burlington | Oakville | Stcatharines | Niagarafalls | Tied |
| --- | --- | --- | --- | --- | --- |
| AccumulatedSurplus | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ | 12/12 |
| AnnualSurplus | ✓✓✓ | ✓✓✓ | ✓✗✓ | ✓✓✓ | 11/12 |
| CashAndEquivalents | ✓✓✓ | ✓✓✓ | ✗✗✓ | ✓✓✓ | 10/12 |
| ConditionalGrants | ✗✓✓ | ✗✓✓ | ✗✗✗ | ✗✗✗ | 4/12 |
| ContractedServices | ✗✗✗ | ✓✓✓ | ✓✓✓ | ✓✓✓ | 9/12 |
| DepreciationAndAmortization | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ | 12/12 |
| EnvironmentalServicesExpenses | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 0/12 |
| GeneralGovernmentExpenses | ✗✗✗ | ✗✗✗ | ✓✗✗ | ✗✗✗ | 1/12 |
| HealthServicesExpenses | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 0/12 |
| InterestExpense | ✓✗✓ | ✓✓✓ | ✓✓✗ | ✓✓✓ | 10/12 |
| InvestmentIncome | ✗✗✓ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 1/12 |
| LongTermDebt | ✓✓✓ | ✓✓✓ | ✗✗✗ | ✓✓✓ | 9/12 |
| NetFinancialAssets | ✓✓✓ | ✓✓✓ | ✓✗✓ | ✓✓✓ | 11/12 |
| PlanningDevelopmentExpenses | ✗✓✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 1/12 |
| PropertyTaxation | ✗✗✓ | ✗✗✗ | ✓✗✗ | ✓✓✓ | 5/12 |
| ProtectionServicesExpenses | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 0/12 |
| RecreationCulturalExpenses | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 0/12 |
| Revenue | ✓✓✓ | ✓✓✓ | ✗✗✗ | ✓✓✓ | 9/12 |
| SalariesWagesBenefits | ✗✗✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ | 10/12 |
| SocialFamilyServicesExpenses | ··· | ✗✗✗ | ✓✓✓ | ✗✗✗ | 3/9 |
| SocialHousingExpenses | ··· | ··· | ··· | ··· | 0/0 |
| TangibleCapitalAssetAdditions | ✗✗✗ | ✗✗✗ | ✗✗✗ | ✗✗✗ | 0/12 |
| TangibleCapitalAssets | ✓✓✓ | ✓✓✓ | ✓✓✓ | ✓✓✓ | 12/12 |
| TaxationOwnPurposes | ✗✗✗ | ✗✗✗ | ✓✓✗ | ✗✗✗ | 2/12 |
| TotalExpenses | ✓✓✓ | ✓✓✓ | ✗✗✗ | ✓✓✓ | 9/12 |
| TotalFinancialAssets | ✓✓✓ | ✓✓✓ | ✓✗✗ | ✓✓✓ | 10/12 |
| TotalLiabilities | ✓✓✓ | ✓✓✓ | ✓✗✗ | ✓✓✓ | 10/12 |
| TransportationServicesExpenses | ✗✗✗ | ✗✗✓ | ✗✗✗ | ✗✗✗ | 1/12 |
| UserFees | ✗✗✗ | ✗✗✗ | ✗✗✓ | ✓✓✓ | 4/12 |
