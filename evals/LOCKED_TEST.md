# Locked test splits

Do not tune on test, and do not read test failures while tuning (CLAUDE.md invariants).

| Eval set | File | SHA-256 | Locked | ADR |
| --- | --- | --- | --- | --- |
| FinanceBench | evals/financebench/split.json | `ee0e7dfbf4b28c2560d4ffeca4b86c81eeead9a523d50b73cad1348a302f0783` | 2026-12-07 | [0013](../docs/decisions/0013-financebench-split.md) |
| Change detection | evals/changes/split.json | `8d5e81e64035af37b0d3d0cef9f93be6c3778c31324423ce8bbfd2f10f5a9650` | 2026-12-15 | [0035](../docs/decisions/0035-change-eval-set.md) |
