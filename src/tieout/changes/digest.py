"""Weekly digest (TASKS.md stage 4): material changes across the watchlist, as a Markdown
file. Sending it by email or Slack is outward-facing and not built (needs approval).

    uv run python -m tieout.changes.digest [--since 2026-12-08] [--base-url http://localhost:5173]

The digest respects the role's ACL scope (SQL pre-filter on the filing). Model-written
explanations go through the same sanitizing as the UI: markdown images and HTML are
removed and links keep only their text, so the file can't make a reader fetch a URL.
"""

from __future__ import annotations

import argparse
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.config import DERIVED_DIR
from tieout.db import ChangeRow, DocumentRow, EntityRow

DIGEST_DIR = DERIVED_DIR / "digests"
BADGES = {"verified": "✓", "unverified": "⚠", "unexplained": "—", "pending": "·"}
TYPE_LABEL = {
    "numeric": "moved",
    "restatement": "restated",
    "risk_added": "risk factor added",
    "risk_removed": "risk factor removed",
    "risk_changed": "risk factor materially changed",
}
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HTML = re.compile(r"</?[a-zA-Z][^>]*>")
_BARE_URL = re.compile(r"\b(?:https?|ftp)://\S+", re.I)


def clean(text: str) -> str:
    t = _MD_IMAGE.sub("", text)
    t = _MD_LINK.sub(r"\1", t)
    t = _HTML.sub("", t)
    t = _BARE_URL.sub("[link removed]", t)
    return " ".join(t.split())


def _money(v: Decimal | None, unit: str | None) -> str:
    if v is None:
        return "—"
    n = float(v)  # display only; all comparisons were done in Decimal by the detector
    if unit == "USD/shares":
        return f"${n:.2f}"
    a, sign = abs(n), "−" if n < 0 else ""
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:,.1f}M"
    return f"{sign}${a:,.0f}"


def build(
    s: Session, since: datetime, scopes: tuple[str, ...] = ("public",), base_url: str = ""
) -> str:
    rows = s.execute(
        select(ChangeRow, DocumentRow, EntityRow)
        .join(DocumentRow, DocumentRow.id == ChangeRow.new_doc_id)
        .join(EntityRow, EntityRow.id == ChangeRow.entity_id)
        .where(ChangeRow.created_at >= since, DocumentRow.acl_scope.in_(scopes))
        .order_by(EntityRow.name, DocumentRow.period_end, ChangeRow.change_type, ChangeRow.id)
    ).all()
    lines = [
        f"# TieOut weekly digest — changes since {since.date()}",
        "",
        "Numbers come from XBRL facts and are computed by code. Badges: ✓ verified · ⚠ unverified · "
        "— unexplained · · not explained yet. Not investment advice.",
        "",
    ]
    if not rows:
        lines.append("No new material changes.")
    current: tuple[str, int] | None = None
    for c, d, e in rows:
        if current != (e.name, d.id):
            current = (e.name, d.id)
            n = sum(1 for _, dd, _ in rows if dd.id == d.id)
            lines += ["", f"## {e.name} — {d.doc_type} {d.fiscal_period or ''} ({n} changes)", ""]
        badge = BADGES.get(c.status, "·")
        link = f" ([evidence]({base_url}/changes/{c.id}))" if base_url else ""
        unit = (c.meta or {}).get("unit")
        if c.change_type in ("numeric", "restatement"):
            pct = f" ({float(c.pct_change) * 100:+.1f}%)" if c.pct_change is not None else ""
            what = (
                f"{c.concept_or_item} {TYPE_LABEL[c.change_type]}: "
                f"{_money(c.old_value, unit)} → {_money(c.new_value, unit)}{pct}"
            )
        else:
            what = f"{TYPE_LABEL[c.change_type]}: {clean(c.concept_or_item)}"
        lines.append(f"- {badge} {what}{link}")
        if c.explanation and c.status != "unexplained":
            lines.append(f"  - {clean(c.explanation)}")
    return "\n".join(lines) + "\n"


def write(text: str, day: date | None = None) -> Path:
    DIGEST_DIR.mkdir(parents=True, exist_ok=True)
    p = DIGEST_DIR / f"digest-{(day or date.today()).isoformat()}.md"
    p.write_text(text)
    return p


def main() -> None:
    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="weekly change digest (file only)")
    ap.add_argument("--since", type=date.fromisoformat, help="default: 7 days ago")
    ap.add_argument("--base-url", default="http://localhost:5173")
    a = ap.parse_args()
    since = (
        datetime.combine(a.since, datetime.min.time(), UTC)
        if a.since
        else datetime.now(UTC) - timedelta(days=7)
    )
    with session_factory()() as s:
        p = write(build(s, since, base_url=a.base_url.rstrip("/")))
    print(p)


if __name__ == "__main__":
    main()
