# ADR 0013: FinanceBench dev/test split

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
The usability check found all 150 open-source questions usable, against the brief's estimate of about 141. The brief asks for a stratified, locked dev/test split, but names no ratio.

## Decision
- **Ratio:** 50/50, giving 75 dev and 75 test questions.
- **Stratification:** by question_type, so each side has 25 metrics-generated, 25 domain-relevant and 25 novel-generated.
- **Unit:** split by question, not by filing, so a filing can appear on both sides.
- **Seed:** 20261207.
- **Lock:** `evals/financebench/split.json` has SHA-256 `ee0e7dfbf4b28c2560d4ffeca4b86c81eeead9a523d50b73cad1348a302f0783`. It is recorded in `evals/LOCKED_TEST.md` and asserted by `tests/test_split_locked.py`.

## Consequences
- "Tuning" means choosing config values on dev. There is no fine-tuning.
- Test results are reported with confidence intervals. With n=75, small gains are noise.
- Any change to the split needs a new ADR.
