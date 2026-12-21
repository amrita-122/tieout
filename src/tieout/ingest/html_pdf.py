"""Render an EDGAR HTML filing to PDF with headless Chromium (ADR 0009, ADR 0042).

The raw HTML stays immutable; the PDF is a derived artifact that goes through the same
Docling path as FinanceBench PDFs. Rendering is offline: JavaScript is disabled and
every network request (images, CSS, fonts, beacons) is aborted, so a filing cannot make
the renderer fetch anything. Blocked URLs are returned for the log.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from tieout.config import DERIVED_DIR

HTML_PDF_DIR = DERIVED_DIR / "html_pdf"


@dataclass
class Rendered:
    pdf: Path
    rendered: bool  # False when the PDF already existed
    blocked: list[str] = field(default_factory=list)


def pdf_path(raw_hash: str) -> Path:
    return HTML_PDF_DIR / f"{raw_hash}.pdf"


def render_pdf(html: Path, out: Path, *, timeout_ms: int = 120_000) -> Rendered:
    """HTML file → PDF (Letter, backgrounds on). Idempotent: an existing PDF is kept."""
    if out.exists():
        return Rendered(out, rendered=False)
    from playwright.sync_api import Route, sync_playwright

    blocked: list[str] = []

    def block(route: Route) -> None:
        url = route.request.url
        if url.startswith(("data:", "about:")):
            route.continue_()
        else:
            blocked.append(url[:200])
            route.abort()

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".pdf.part")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(java_script_enabled=False, offline=True)
            ctx.route("**/*", block)
            page = ctx.new_page()
            page.set_content(
                html.read_text(errors="replace"), wait_until="load", timeout=timeout_ms
            )
            page.pdf(path=str(tmp), format="Letter", print_background=True)
        finally:
            browser.close()
    tmp.rename(out)
    return Rendered(out, rendered=True, blocked=blocked)
