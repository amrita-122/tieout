# Change-detection eval set (ADRs 0010, 0035)

- `split.json`: locked company split (5 dev / 5 test 10-K companies; JPMorgan's 10-Q pair by the same draw; 2 + 2 risk-factor pairs). Hash in `evals/LOCKED_TEST.md`.
- `numeric_sheet.csv`: 112 rows = 16 pairs × 7 concepts. Hand-checked by the user.
- `risk_sheet.csv`: risk-factor alignment for the 4 risk pairs. Hand-labelled by the user.

## Labelling page (easiest)
A local web page shows each value next to its PDF page and saves every click into these CSVs:

```bash
LABEL_UI=true uv run uvicorn tieout.api.app:app --port 8014              # terminal 1
cd web && TIEOUT_API=http://127.0.0.1:8014 npx vite --port 5175 --bypass-lock   # terminal 2
```
Open http://localhost:5175/label. Use ← → to move, `u` for the next unlabelled row, and `o` / `n` for ok / n/a on the selected value. Set `LABEL_UI` on the command line, not in `.env`, so the Docker app never serves it. Editing the CSVs in a spreadsheet works too; both give the same result.

## How to check `numeric_sheet.csv`
Each row is one concept for one (new filing, old filing) pair. Values are shown at `scale` (1000000 = in millions; EPS at 1). The `*_pdf_page` columns are 1-based PDF pages (what a PDF viewer shows) where the value was found. The PDFs are in `data/raw/financebench/`.

For each of the three values, open the filing at that page and fill the matching `check_*` column:
- `ok`: the filing shows this value for this period;
- a number (at `scale`): the filing shows a different value; write the filing's value;
- `na`: the filing does not report this concept for this period (e.g. no operating income line).

Columns:
- `xbrl_new_current`: the **new** filing, its own period (`new_period_end`).
- `xbrl_new_prior`: the **new** filing's comparative column for the prior period (`old_period_end`).
- `xbrl_old_current`: the **old** filing, its own period (`old_period_end`).

If a value is blank (no XBRL value) but the filing reports one, write the filing's number.

Use `note` for anything odd (a different line item, a restated label, a segment-only figure).

Gold labels are then derived by code: "material move" from new_current vs new_prior under the configured materiality rule, and "restatement" when new_prior ≠ old_current. Precision and recall are reported only against these checked values (ADR 0010). Please don't look at the detector's output while labelling.

## How to label `risk_sheet.csv`
Each line is one step of Claude's proposed alignment between the old and new filing's Item 1A risk items (`proposed` = matched / added / removed). Titles and 1-based PDF pages are given for each side. Use `old_idx` / `new_idx` to refer to items.

- `gold_partner`:
  - `ok`: the proposal is right (the pair is the same risk; or the item really has no counterpart);
  - `none`: the proposed pair is **not** the same risk (each side then counts as removed / added, unless another line links it);
  - `old:<idx>` or `new:<idx>`: the item's true counterpart on the other side.
- `gold_change`, only for items that have a counterpart:
  - `unchanged`: same risk; dates rolled forward or rewording only;
  - `minor`: small additions or deletions that don't change the risk's nature or severity;
  - `material`: a new exposure or event, one dropped, or a clearly different likelihood, severity or impact.

The matcher's scores are shown; the classifier's labels are not (so they can't bias the labels).
