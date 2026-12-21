# Locked test splits

Do not tune on test, and do not read test failures while tuning (CLAUDE.md invariants).

| Eval set | File | SHA-256 | Locked | ADR |
| --- | --- | --- | --- | --- |
| FinanceBench | evals/financebench/split.json | `ee0e7dfbf4b28c2560d4ffeca4b86c81eeead9a523d50b73cad1348a302f0783` | 2026-12-07 | [0013](../docs/decisions/0013-financebench-split.md) |
| Change detection | evals/changes/split.json | `8d5e81e64035af37b0d3d0cef9f93be6c3778c31324423ce8bbfd2f10f5a9650` | 2026-12-15 | [0035](../docs/decisions/0035-change-eval-set.md) |
| Municipal (transfer) | evals/municipal/split.json | `e509748eb13de9e1dd82dd83a1025afcdc6d35529d691e01de2f7f5896ecad4e` | 2026-12-20 | [0066](../docs/decisions/0066-municipal-eval-set.md) |

## Municipal question files (stage 7)

The split names ids from two frozen files; changing either would change what the split means.

| File | SHA-256 |
| --- | --- |
| evals/municipal/numeric.jsonl | `c2c8894eaf97fcf26e93707dd4ff1adc702a8e254262997a39c9e942e911ee66` |
| evals/municipal/narrative.jsonl | `d68aa90e65ba9456ac5c5fee01c5162617c99c2b89801d61ca079eab8d495841` |
