"""HTML → PDF with headless Chromium, offline (ADR 0009). Skips if Chromium is missing."""

from pathlib import Path

import pypdfium2 as pdfium
import pytest

from tieout.ingest.html_pdf import render_pdf

FIX = Path(__file__).parent / "fixtures" / "edgar" / "synx-20231231.htm"


def test_render_is_offline_keeps_text_and_pages(tmp_path: Path) -> None:
    out = tmp_path / "x.pdf"
    try:
        r = render_pdf(FIX, out)
    except Exception as e:  # browser not installed in this environment
        if "Executable doesn't exist" in str(e):
            pytest.skip("playwright chromium not installed")
        raise
    assert r.rendered and out.exists()
    assert any("evil.example" in u for u in r.blocked)  # remote CSS/image never fetched
    pdf = pdfium.PdfDocument(str(out))
    assert len(pdf) == 2  # the page break survives
    text = pdf[0].get_textpage().get_text_range()
    assert "Net sales were $1,234 million" in text and "SCRIPT RAN" not in text
    pdf.close()
    again = render_pdf(FIX, out)
    assert not again.rendered  # idempotent
