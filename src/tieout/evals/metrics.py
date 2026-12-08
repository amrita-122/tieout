"""Eval metrics. Definitions are documented in evals/METRICS.md; keep the two in sync.

Retrieval metrics are page-level: a retrieved chunk is relevant when its
(document, page) pair is one of the question's gold evidence pages.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

Page = tuple[str, int]  # (doc_name, 0-based page index)


# ---------- retrieval ----------


def doc_recall_at_k(retrieved: Sequence[Page], gold: set[Page], k: int) -> float:
    gold_docs = {d for d, _ in gold}
    got = {d for d, _ in retrieved[:k]}
    return len(gold_docs & got) / len(gold_docs) if gold_docs else 0.0


def page_recall_at_k(retrieved: Sequence[Page], gold: set[Page], k: int) -> float:
    return len(gold & set(retrieved[:k])) / len(gold) if gold else 0.0


def precision_at_k(retrieved: Sequence[Page], gold: set[Page], k: int) -> float:
    top = retrieved[:k]
    return sum(1 for p in top if p in gold) / k if k else 0.0


def mrr(retrieved: Sequence[Page], gold: set[Page]) -> float:
    for i, p in enumerate(retrieved, 1):
        if p in gold:
            return 1.0 / i
    return 0.0


def ndcg_at_k(retrieved: Sequence[Page], gold: set[Page], k: int) -> float:
    """Binary relevance; a gold page counts once (its first occurrence)."""
    seen: set[Page] = set()
    dcg = 0.0
    for i, p in enumerate(retrieved[:k], 1):
        if p in gold and p not in seen:
            dcg += 1.0 / math.log2(i + 1)
            seen.add(p)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(k, len(gold)) + 1))
    return dcg / ideal if ideal else 0.0


# ---------- numbers ----------

_SCALES = {
    "thousand": 1e3,
    "k": 1e3,
    "million": 1e6,
    "mn": 1e6,
    "m": 1e6,
    "billion": 1e9,
    "bn": 1e9,
    "b": 1e9,
}
_NUM = re.compile(
    r"(?P<neg>[-−(])?\s*\$?\s*(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*\)?\s*"
    r"(?P<pct>%|percent)?\s*(?P<scale>thousand|million|billion|mn|bn|[kmb]\b)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Num:
    value: float  # as written, sign applied, scale word NOT applied
    decimals: int  # digits after the decimal point as written
    scale: float  # multiplier from a scale word (1 if none)
    percent: bool

    @property
    def half_unit(self) -> float:
        return 0.5 * 10.0 ** (-self.decimals)


def extract_numbers(text: str) -> list[Num]:
    out = []
    for m in _NUM.finditer(text):
        raw = m.group("num").replace(",", "")
        dec = len(raw.split(".")[1]) if "." in raw else 0
        val = float(raw)
        if m.group("neg") and m.group("neg") in "-−(":
            val = -val
        scale = _SCALES.get((m.group("scale") or "").lower(), 1.0)
        out.append(Num(val, dec, scale, bool(m.group("pct"))))
    return out


def _candidates(n: Num) -> list[tuple[float, float]]:
    """(value, tolerance) readings of a number: as written and with its scale applied.

    Percentages may also be written as fractions (12.5% ~ 0.125).
    """
    c = [(n.value, n.half_unit), (n.value * n.scale, n.half_unit * n.scale)]
    if n.percent:
        c.append((n.value / 100, n.half_unit / 100))
    return c


def numbers_match(pred: Num, gold: Num) -> bool:
    """Match within half a unit of the last digit shown by the less precise number.

    Questions state units ("in USD millions") that answers may restate with a scale
    word ("$1.58 billion"). Only when the prediction carries a scale word is gold
    also read as thousands/millions/billions, so "2,018" never matches a gold "2".
    Magnitudes are compared: sign conventions differ ("a decrease of 5" vs "-5").
    """
    factors = (1.0, 1e3, 1e6, 1e9) if pred.scale != 1.0 else (1.0,)
    for pv, pt in _candidates(pred):
        for gv, gt in _candidates(gold):
            for f in factors:
                g, tol = gv * f, max(pt, gt * f)
                if abs(abs(pv) - abs(g)) <= tol:
                    return True
    return False


def numeric_applicable(gold_answer: str, max_len: int = 60) -> bool:
    """A question is scored for numeric match when its gold answer is a short numeric answer."""
    return len(gold_answer) <= max_len and bool(extract_numbers(gold_answer))


def numeric_match(pred_answer: str, gold_answer: str) -> bool:
    golds = extract_numbers(gold_answer)
    if not golds:
        return False
    gold = golds[0]
    return any(numbers_match(p, gold) for p in extract_numbers(pred_answer))


# ---------- aggregation ----------


def bootstrap_ci(
    values: Sequence[float],
    stat: Callable[[Sequence[float]], float] | None = None,
    n: int = 2000,
    seed: int = 0,
) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    stat = stat or (lambda xs: sum(xs) / len(xs))
    rng = random.Random(seed)
    k = len(values)
    samples = sorted(stat([values[rng.randrange(k)] for _ in range(k)]) for _ in range(n))
    return samples[int(0.025 * n)], samples[int(0.975 * n) - 1]


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return float("nan")
    xs = sorted(values)
    idx = min(len(xs) - 1, max(0, math.ceil(q / 100 * len(xs)) - 1))
    return float(xs[idx])
