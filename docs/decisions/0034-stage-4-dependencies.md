# ADR 0034: Stage-4 dependencies and page renders for the evidence view

- **Status:** accepted
- **Date:** 2026-12-15
- **Decided by:** the user (2026-12-15)

## Context
Stage 4 needs the investigator agent (LangGraph), the REST API (FastAPI), risk-factor matching (Hungarian assignment) and the frontend. Only the stage-1 list (ADR 0012) and later additions (ADRs 0014, 0019) are approved. The brief suggests a browser PDF viewer (e.g. react-pdf) for highlights.

## Options
1. PNG page renders with pypdfium2 (already approved, ADR 0014), highlights drawn as CSS boxes from the stored Docling bboxes. Small web dependency list.
2. react-pdf (pdf.js) in the browser. Heavier; highlight coordinates must be mapped to the pdf.js viewport.

## Decision
Option 1.
- **Python:** `langgraph`, `fastapi`, `uvicorn`; `scipy` becomes an explicit dependency (already installed via sentence-transformers) for `linear_sum_assignment`.
- **Web (`web/`):** Vite, React, TypeScript, react-router, vitest. No react-pdf.
- **Pages:** rendered on demand to PNG with pypdfium2, cached under `data/derived/renders/`, path stored in `pages.render_path` (ADR 0015).

## Consequences
- Deviates from the brief's "PDF viewer component" wording; this ADR overrides it.
- Text in the evidence view is not selectable (it is an image); the extracted page text stays available through the API.
- The stage-5 deletion transaction must also remove renders (ADR 0015 already notes this).
