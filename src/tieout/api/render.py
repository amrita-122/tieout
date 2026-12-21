"""Page renders for the evidence view (ADR 0034): PNG via pypdfium2, cached on disk.

The raw PDF is checked against the document's raw_hash before its first render, so a
replaced file can never be shown as evidence for a document.
"""

from __future__ import annotations

import hashlib
import threading
from functools import lru_cache
from pathlib import Path

from tieout.config import DERIVED_DIR, REPO_ROOT
from tieout.evals.financebench import FB_DIR

RENDER_DIR = DERIVED_DIR / "renders"
RENDER_SCALE = 2.0  # 144 dpi
_lock = threading.Lock()  # pdfium is not thread-safe


@lru_cache(maxsize=1)
def _municipal_pdfs() -> dict[str, Path]:
    from tieout.ingest.municipal import load_sources

    return {src.title: src.dest for src in load_sources()}


@lru_cache(maxsize=256)
def raw_pdf(title: str, raw_hash: str) -> Path:
    p = FB_DIR / "pdfs" / f"{title}.pdf"
    if not p.exists():
        p = _municipal_pdfs().get(title, p)  # stage 7: data/raw/municipal (sources.yaml)
    if not p.exists():
        # Live EDGAR filings: raw_hash is the raw HTML's; the page images come from its
        # derived PDF (ADR 0009), the same file Docling parsed.
        from tieout.ingest.html_pdf import pdf_path

        derived = pdf_path(raw_hash)
        if derived.exists():
            return derived
        raise FileNotFoundError(f"no raw PDF for {title}")
    if hashlib.sha256(p.read_bytes()).hexdigest() != raw_hash:
        raise ValueError(f"raw PDF for {title} does not match its raw_hash")
    return p


@lru_cache(maxsize=4096)
def page_size(title: str, raw_hash: str, page_no: int) -> tuple[float, float]:
    """(width, height) in PDF points: the coordinate space of the stored boxes."""
    import pypdfium2

    with _lock:
        doc = pypdfium2.PdfDocument(raw_pdf(title, raw_hash))
        try:
            w, h = doc[page_no].get_size()
        finally:
            doc.close()
    return float(w), float(h)


def render_page(title: str, raw_hash: str, page_no: int) -> Path:
    """PNG of one page (0-based), rendered once and cached under data/derived/renders/."""
    import pypdfium2

    out = RENDER_DIR / raw_hash[:16] / f"{page_no}.png"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        doc = pypdfium2.PdfDocument(raw_pdf(title, raw_hash))
        try:
            img = doc[page_no].render(scale=RENDER_SCALE).to_pil()
        finally:
            doc.close()
    tmp = out.with_suffix(".part.png")
    img.save(tmp, format="PNG", optimize=True)
    tmp.rename(out)
    return out


def rel(p: Path) -> str:
    return str(p.relative_to(REPO_ROOT))
