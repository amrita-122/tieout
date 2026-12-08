# ADR 0009: Live EDGAR HTML filings are rendered to PDF

- **Status:** accepted
- **Date:** 2026-12-07
- **Decided by:** the user (2026-12-07)

## Context
Live EDGAR filings are HTML (iXBRL) with no reliable page numbers. Page recall, the pages table and the PDF evidence view all assume pages.

## Decision
Render each HTML filing to PDF with headless Chromium (e.g. Playwright print-to-PDF). The PDF is stored as a derived artifact next to the immutable raw HTML, then goes through the same Docling path.

## Consequences
One ingestion and evidence path for every document. Adds a browser dependency (installed in stage 5, so its approval comes up then). Page breaks follow the filing's print CSS, so page numbers may differ slightly from the filer's own PDF. Note this in the README.
