# FinanceBench (open-source set)

- **Source:** https://github.com/patronus-ai/financebench, commit `cc39aeb` (2024-12-03).
- **Licence:** CC-BY-NC-4.0.
- **Raw files:** downloaded to `data/raw/financebench/` (gitignored). `manifest.json` there records the URL, retrieval time and SHA-256 of each file. Re-download with `uv run python -m tieout.evals.financebench`.

## Usability check (2026-12-07)
Run with `uv run python -m tieout.evals.usable`. Results are in `usability.json`.

- **150 of 150 questions are usable.** The brief expected about 141. The repo's broken documents appear to have been fixed since.
- **84 PDFs**, 12,013 pages in total, all of which open in PyMuPDF. 77 pages are near-empty (fewer than 20 characters of text).
- **`evidence_page_num` is 0-based.** It is a PyMuPDF page index. Mean evidence-token overlap is 0.985 at offset 0, against 0.27 at −1 and 0.33 at +1.
- **Evidence match:** the lowest per-question score is 0.68 (threshold 0.6), and 139 of 150 questions score at least 0.95.
- **Question types:** 50 metrics-generated, 50 domain-relevant and 50 novel-generated.
- **Documents behind the questions:** 64 10-Ks, 8 10-Qs, 6 earnings releases and 6 8-Ks.

## Split
75 dev and 75 test questions, stratified by question type ([ADR 0013](../../docs/decisions/0013-financebench-split.md)). The test split is locked; see `../LOCKED_TEST.md`.
