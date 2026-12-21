"""Numbers in claims: parse as written, compare with tolerance, rewrite corrected values.

Tolerance (BRIEF.md › Claim verifier): a written number matches a fact when they agree
within ±0.5 of the last digit shown, at the scale the claim states. "$51.2 billion"
matches 51,217,000,000 (±50M); "$51,217 million" matches it exactly; "9.6%" matches a
calculation of 9.6489 (percent) or 0.096489 (fraction).

Decimal throughout; no floats near money.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_SCALE = {
    "thousand": Decimal(10) ** 3,
    "k": Decimal(10) ** 3,
    "million": Decimal(10) ** 6,
    "mn": Decimal(10) ** 6,
    "m": Decimal(10) ** 6,
    "mm": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9,
    "bn": Decimal(10) ** 9,
    "b": Decimal(10) ** 9,
    "trillion": Decimal(10) ** 12,
}
NUM = re.compile(
    r"(?P<neg>[-−(])?\s*(?P<cur>\$|USD\s?)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*\))?"
    r"(?:\s*(?P<pct>%|percent\b)|\s*(?P<scale>thousand|million|billion|trillion|mn|bn|mm|[kmb])\b)?",
    re.IGNORECASE,
)
_YEARISH = re.compile(r"^(19|20)\d{2}$")
_REF_BEFORE = re.compile(
    r"(?:\b(?:item|items|note|notes|part|page|pages|p\.|section|exhibit|rule|form)\s*)$", re.I
)
_MONTH_BEFORE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s*$", re.I
)
_FORM_AFTER = re.compile(r"^-?[A-Z](?:s\b|(?![a-z]))")  # 10-K, 10-Q, 8-K, S-1
# dates (2017-01-31, 12/31/2017, 31.12.2017) are masked before numbers are read
# Company names that look like amounts: "3M" is 3M Company, not 3 million. Only bare, with
# no currency sign ("$3M" stays an amount). Add a name here when a filer like it is added.
_NAMES = re.compile(r"(?<![$€£¥\w.,])3M\b")
_DATES = re.compile(
    r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{1,2}\.\d{1,2}\.\d{4}\b"
)
_DURATION_AFTER = re.compile(
    r"^(?:-(?:year|yr|month|week|day|quarter)\b|\s(?:year|yr|month|week|quarter)s?\b)", re.I
)  # "3-year average", "12-month period", "4 quarters"; not "45 days" or "50 basis points"
_OPERATOR_BEFORE = re.compile(r"[×x*/÷]\s*$")  # "× 100", "/ 2" inside a shown formula


@dataclass(frozen=True)
class Written:
    text: str  # the matched span
    start: int
    end: int
    value: Decimal  # sign applied, scale applied
    shown: Decimal  # as written (sign applied), before scale
    decimals: int
    scale: Decimal
    percent: bool
    currency: bool

    @property
    def tolerance(self) -> Decimal:
        return Decimal("0.5") * Decimal(10) ** (-self.decimals) * self.scale


def parse_numbers(text: str, *, skip_years: bool = True) -> list[Written]:
    """Numbers as written in `text`. Bare 4-digit years and citation ids are skipped."""
    out = []
    text = _DATES.sub(lambda m: " " * len(m.group(0)), text)  # same offsets, no digits
    text = _NAMES.sub(lambda m: " " * len(m.group(0)), text)
    for m in NUM.finditer(text):
        raw = m.group("num")
        plain = raw.replace(",", "")
        pre = text[max(0, m.start("num") - 2) : m.start("num")]
        if pre.endswith(("[C", "[F", "[K", "FY", "Q")) or pre[-1:] in ("C", "F", "K", "Q"):
            continue  # [C3], FY2022, Q2
        has_unit = m.group("cur") or m.group("pct") or m.group("scale")
        # "COVID-19", "Tier-1", "S-8": a hyphen right after a letter joins a name, it is
        # not a minus sign (ADR 0072). Bare, it is not a quantity at all.
        hyphen_name = m.group("neg") == "-" and m.start() > 0 and text[m.start() - 1].isalpha()
        if hyphen_name and not has_unit:
            continue
        if skip_years and _YEARISH.match(plain) and not has_unit:
            continue
        if not has_unit and _not_a_quantity(text, m.start("num"), m.end("num"), plain):
            continue
        dec = len(plain.split(".")[1]) if "." in plain else 0
        shown = Decimal(plain)
        if m.group("neg") and m.group("neg") in "-−(" and not hyphen_name:
            shown = -shown
        scale = _SCALE.get((m.group("scale") or "").lower(), Decimal(1))
        out.append(
            Written(
                text=m.group(0).strip(),
                start=m.start(),
                end=m.end(),
                value=shown * scale,
                shown=shown,
                decimals=dec,
                scale=scale,
                percent=bool(m.group("pct")),
                currency=bool(m.group("cur")),
            )
        )
    return out


def _not_a_quantity(text: str, start: int, end: int, plain: str) -> bool:
    """Form names (10-K), item/note/page references, and days of the month."""
    before = text[max(0, start - 12) : start]
    after = text[end : end + 3]
    if after.startswith("-") and _FORM_AFTER.match(after):
        return True
    if _REF_BEFORE.search(before):
        return True
    if _DURATION_AFTER.match(text[end : end + 10]) and "." not in text[start:end]:
        return True  # whole-number durations only: "93.86 days" is a value
    if _OPERATOR_BEFORE.search(before):
        return True
    return "." not in plain and int(plain) <= 31 and bool(_MONTH_BEFORE.search(before))


def significant_digits(w: Written) -> int:
    digits = str(abs(w.shown)).replace(".", "").lstrip("0")
    return len(digits.rstrip("0")) if "." not in str(w.shown) else len(digits)


def matches(w: Written, target: Decimal, *, allow_unit_scales: bool = True) -> bool:
    """Does the written number equal `target` within tolerance?

    Percentages also match a fraction target (9.6% ~ 0.096). When the claim has no
    scale word, it may still be stated in thousands/millions/billions of the target's
    unit ("revenue of 51,217" for $51,217M), so those readings are tried too unless
    `allow_unit_scales` is False. Magnitudes are compared ("decline of 5%" vs -5).
    """
    tv = abs(target)
    readings = [(abs(w.value), w.tolerance)]
    if w.percent:
        readings.append((abs(w.value) / 100, w.tolerance / 100))
    if allow_unit_scales and w.scale == 1 and not w.percent:
        for f in (Decimal(10) ** 3, Decimal(10) ** 6, Decimal(10) ** 9):
            readings.append((abs(w.value) * f, w.tolerance * f))
    return any(abs(v - tv) <= tol for v, tol in readings)


def rewrite(w: Written, target: Decimal) -> str:
    """`target` written the way `w` was: same scale word, decimals, currency, sign style."""
    value = target / w.scale
    if w.percent and abs(target) < 1 and abs(w.shown) >= 1:
        value = target * 100
    # never more decimals than the target has: "-12.760763%" corrected to a K value of
    # -12.8 is "-12.8%", not "-12.800000%"
    exp = value.normalize().as_tuple().exponent
    places = min(w.decimals, max(0, -exp)) if isinstance(exp, int) else w.decimals
    q = Decimal(10) ** (-places) if places else Decimal(1)
    num = abs(value).quantize(q)
    s = f"{num:,.{places}f}" if "," in w.text or abs(num) >= 10000 else f"{num:.{places}f}"
    neg = value < 0
    cur = "$" if w.currency else ""
    unit = ""
    if w.percent:
        unit = "%"
    elif w.scale != 1:
        m = NUM.match(w.text)
        unit = f" {m.group('scale')}" if m and m.group("scale") else ""
    body = f"{cur}{s}{unit}"
    if neg and w.text.lstrip().startswith("("):
        return f"({body})"
    return f"-{body}" if neg and w.shown < 0 else body
