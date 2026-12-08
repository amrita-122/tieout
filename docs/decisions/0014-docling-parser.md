# ADR 0014: Docling as the stage-2 parser, OCR off

- **Status:** accepted
- **Date:** 2026-12-08
- **Decided by:** the user (2026-12-08), OPEN_QUESTIONS #11

## Context
The brief names Docling as the parser, but ADR 0012 approved stage-1 dependencies only. Docling is MIT-licensed and pulls in CPU torch, docling-core/-parse and pypdfium2 (~1–2 GB). On first run it downloads its layout and TableFormer models from Hugging Face.

## Options
1. Docling, OCR off: born-digital filings need no OCR; faster.
2. Docling with its default pipeline (OCR on): slower; only helps scanned PDFs.
3. Defer Docling and keep PyMuPDF: parsing stays blocked.

## Decision
Option 1. Add `docling`. OCR is disabled; TableFormer runs in accurate mode. Page renders use pypdfium2 (shipped with Docling, Apache/BSD) so new code does not depend on AGPL PyMuPDF.

## Consequences
- PyMuPDF stays only for the naive baseline row (ADR 0012).
- A scanned document will produce empty pages; the ingest check flags any document with empty pages instead of silently passing.
- Model weights download once to the Hugging Face cache (no account, no cost).
