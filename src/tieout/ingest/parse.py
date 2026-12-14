"""Docling parse with a raw_hash-keyed cache (ADR 0014, ADR 0016).

The Docling document JSON is written to data/derived/docling/<raw_hash>.json, with a
sidecar <raw_hash>.meta.json recording the parser config and Docling version. A cache
entry whose config differs is re-parsed. Raw files are never modified.

`python -m tieout.ingest.parse` parses every FinanceBench PDF as a resumable batch.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

from tieout.config import DERIVED_DIR

DOCLING_DIR = DERIVED_DIR / "docling"
log = logging.getLogger(__name__)

# ADR 0014: OCR off (born-digital filings), TableFormer accurate.
PARSER_CONFIG: dict[str, Any] = {
    "parser": "docling",
    "do_ocr": False,
    "do_table_structure": True,
    "table_mode": "accurate",
    "device": "cpu",
}


def parser_config() -> dict[str, Any]:
    return {**PARSER_CONFIG, "docling": version("docling"), "docling_core": version("docling-core")}


@dataclass(frozen=True)
class CachePaths:
    doc: Path
    meta: Path


def cache_paths(raw_hash: str, root: Path = DOCLING_DIR) -> CachePaths:
    return CachePaths(root / f"{raw_hash}.json", root / f"{raw_hash}.meta.json")


def is_cached(raw_hash: str, root: Path = DOCLING_DIR) -> bool:
    p = cache_paths(raw_hash, root)
    if not (p.doc.exists() and p.meta.exists()):
        return False
    meta = json.loads(p.meta.read_text())
    return bool(meta.get("config") == parser_config())


@lru_cache(maxsize=1)
def _converter(num_threads: int) -> Any:
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        TableFormerMode,
        TableStructureOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        table_structure_options=TableStructureOptions(mode=TableFormerMode.ACCURATE),
    )
    opts.accelerator_options = AcceleratorOptions(num_threads=num_threads, device="cpu")
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )


def parse_pdf(
    pdf: Path, raw_hash: str, *, root: Path = DOCLING_DIR, num_threads: int = 8
) -> tuple[Path, bool]:
    """Parse `pdf` into the cache unless a matching entry exists. Returns (json path, parsed)."""
    p = cache_paths(raw_hash, root)
    if is_cached(raw_hash, root):
        return p.doc, False
    root.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    res = _converter(num_threads).convert(pdf)
    secs = time.perf_counter() - t0
    doc = res.document
    tmp = p.doc.with_suffix(".json.part")
    doc.save_as_json(tmp)
    tmp.rename(p.doc)
    p.meta.write_text(
        json.dumps(
            {
                "config": parser_config(),
                "status": str(res.status),
                "pages": len(doc.pages),
                "seconds": round(secs, 1),
                "source_file": pdf.name,
            },
            indent=2,
        )
    )
    return p.doc, True


def load_docling(raw_hash: str, root: Path = DOCLING_DIR) -> Any:
    from docling_core.types.doc.document import DoclingDocument

    return DoclingDocument.load_from_json(cache_paths(raw_hash, root).doc)


def _batch(limit: int | None, num_threads: int) -> None:
    from tieout.evals.financebench import MANIFEST, PDF_DIR

    files = json.loads(MANIFEST.read_text())["files"]
    pdfs = sorted(
        ((rel, m["sha256"]) for rel, m in files.items() if rel.startswith("pdfs/")),
        key=lambda x: (PDF_DIR.parent / x[0]).stat().st_size,  # small first: early feedback
    )
    done = 0
    for rel, h in pdfs[:limit]:
        path = PDF_DIR.parent / rel
        try:
            _, parsed = parse_pdf(path, h, num_threads=num_threads)
        except Exception:  # one bad PDF must not stop the batch; it stays uncached
            log.exception("parse failed: %s", rel)
            continue
        done += 1
        meta = json.loads(cache_paths(h).meta.read_text())
        print(
            f"[{done}/{len(pdfs)}] {'parsed' if parsed else 'cached'} {path.name} "
            f"pages={meta['pages']} secs={meta['seconds']}",
            flush=True,
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)
    _batch(a.limit, a.threads)
