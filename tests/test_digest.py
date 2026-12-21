"""Weekly digest: sanitizing and rendering (offline) + a DB smoke test."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError

from tieout.changes.digest import build, clean


def test_clean_removes_images_links_html_and_urls() -> None:
    t = "Sales fell [C1]. ![x](https://evil.example/p?d=1) see [here](https://evil.example) <b>x</b> https://evil.example/a"
    out = clean(t)
    assert "evil" not in out and "<b>" not in out
    assert out.startswith("Sales fell [C1].") and "here" in out and "[link removed]" in out


@pytest.mark.db
def test_digest_from_db_has_corning() -> None:
    from tieout.db import session_factory

    try:
        with session_factory()() as s:
            text = build(s, datetime.now(UTC) - timedelta(days=3650), base_url="http://app")
    except OperationalError:
        pytest.skip("local Postgres not running")
    if "Corning" not in text:
        pytest.skip("change reports not built")
    assert "## Corning — 10-K FY2022" in text
    assert "NetIncome moved: $1.91B → $1.32B (-31.0%)" in text
    assert "(http://app/changes/" in text
