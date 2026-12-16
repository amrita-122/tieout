"""Change-detection scorer (ADRs 0010, 0035; definitions in evals/METRICS.md).

Numeric (from evals/changes/numeric_sheet.csv, hand-checked):
- a row's three values are the user's checks: "ok" → the XBRL value shown, a number →
  that number (at `scale`), "na" → not reported; blank → row not labelled yet;
- gold material move: new_current vs new_prior (old_current if the new filing has no
  comparative) under the configured materiality rule, the same rule the detector uses:
  the metric measures whether XBRL-based detection reproduces what the filing text shows;
- gold restatement: new_prior vs old_current differ beyond rounding (`is_restated`);
- predictions: the detector (changes/numeric.py) recomputed live for the same rows.

Risk factors (from evals/changes/risk_sheet.csv): gold added / removed / materially
changed items from the user's corrected alignment; predictions from changes/risk.py.

Per type: precision, recall, F1 (95% Wilson intervals for P and R), and the false-flag
rate = false positives / gold negatives among the scored items.

    uv run python -m tieout.evals.change_score --split dev [--risk]
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from tieout.changes.numeric import DEFAULT_MATERIALITY, is_material, is_restated
from tieout.evals.changes import NUMERIC_SHEET, RISK_SHEET, file_sha256, load_split

Key = tuple[str, str]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def prf(gold: set[Key], pred: set[Key], universe: set[Key]) -> dict[str, Any]:
    pred = pred & universe
    tp, fp, fn = len(gold & pred), len(pred - gold), len(gold - pred)
    neg = len(universe - gold)
    p = tp / (tp + fp) if tp + fp else float("nan")
    r = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * p * r / (p + r) if tp else (0.0 if (tp + fp) and (tp + fn) else float("nan"))
    return {
        "precision": p,
        "recall": r,
        "f1": f1,
        "precision_ci": wilson(tp, tp + fp),
        "recall_ci": wilson(tp, tp + fn),
        "false_flag_rate": fp / neg if neg else float("nan"),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "n_gold": len(gold),
        "n_items": len(universe),
    }


# --- numeric ------------------------------------------------------------------------

CHECKS = ("new_current", "new_prior", "old_current")


def checked_value(row: dict[str, str], which: str) -> tuple[bool, Decimal | None]:
    """(labelled, value in base units) for one of the three checked values."""
    raw = (row.get(f"check_{which}") or "").strip().lower()
    if not raw:
        return False, None
    if raw == "na":
        return True, None
    scale = Decimal(row["scale"])
    src = row[f"xbrl_{which}"] if raw == "ok" else raw.replace(",", "").replace("$", "")
    if not src:
        return True, None  # "ok" on a blank XBRL value = not reported
    try:
        return True, Decimal(src) * scale
    except InvalidOperation as e:
        raise ValueError(f"bad check value {raw!r} in {row['pair']} {row['concept']}") from e


@dataclass
class NumericGold:
    material: set[Key]
    restated: set[Key]
    universe: set[Key]
    unlabelled: list[Key]


def numeric_gold(
    rows: list[dict[str, str]], pairs: set[str], rule: dict[str, Any] | None = None
) -> NumericGold:
    material: set[Key] = set()
    restated: set[Key] = set()
    universe: set[Key] = set()
    unlabelled: list[Key] = []
    for r in rows:
        if r["pair"] not in pairs:
            continue
        key = (r["pair"], r["concept"])
        got = {w: checked_value(r, w) for w in CHECKS}
        if not all(lab for lab, _ in got.values()):
            unlabelled.append(key)
            continue
        universe.add(key)
        cur, np_, oc = (got[w][1] for w in CHECKS)
        prior = np_ if np_ is not None else oc
        if cur is not None and prior is not None and is_material(prior, cur, r["unit"], rule):
            material.add(key)
        if np_ is not None and oc is not None and is_restated(np_, oc):
            restated.add(key)
    return NumericGold(material, restated, universe, unlabelled)


def numeric_predictions(
    s: Any, pairs: set[str], concepts: tuple[str, ...], rule: dict[str, Any] | None
) -> tuple[set[Key], set[Key]]:
    from tieout.changes.comparable import load_filings
    from tieout.changes.comparable import pairs as all_pairs
    from tieout.changes.numeric import concept_values, diff
    from tieout.db import DocumentRow
    from tieout.evals.changes import pair_id

    material: set[Key] = set()
    restated: set[Key] = set()
    for n, o in all_pairs(load_filings(s)):
        nd, od = s.get(DocumentRow, n.id), s.get(DocumentRow, o.id)
        pid = pair_id(nd.title, od.title)
        if pid not in pairs:
            continue
        for c in concepts:
            for ch in diff(concept_values(s, n, o, c, nd.accession_no, od.accession_no), rule):
                if ch.change_type == "numeric" and ch.material:
                    material.add((pid, c))
                elif ch.change_type == "restatement":
                    restated.add((pid, c))
    return material, restated


def score_numeric(s: Any, split: str, rule: dict[str, Any] | None = None) -> dict[str, Any]:
    from tieout.evals.changes import SHEET_CONCEPTS

    pairs = set(load_split()[split]["pairs"])
    with NUMERIC_SHEET.open() as fh:
        rows = list(csv.DictReader(fh))
    gold = numeric_gold(rows, pairs, rule)
    pm, pr = numeric_predictions(s, pairs, SHEET_CONCEPTS, rule)
    return {
        "numeric": prf(gold.material, pm, gold.universe),
        "restatement": prf(gold.restated, pr, gold.universe),
        "labelled_rows": len(gold.universe),
        "unlabelled_rows": len(gold.unlabelled),
    }


# --- risk factors ---------------------------------------------------------------------


@dataclass
class RiskGold:
    added: set[Key]
    removed: set[Key]
    changed: set[Key]
    new_items: set[Key]
    old_items: set[Key]
    unlabelled: int


def risk_gold(rows: list[dict[str, str]], pairs: set[str]) -> RiskGold:
    """Gold from the corrected alignment. Per sheet line, `gold_partner` is:
    "ok" (the proposal is right), "none" (no partner on the other side), or
    "old:<idx>" / "new:<idx>" (the true partner); `gold_change` labels a matched pair
    unchanged / minor / material."""
    links: dict[str, set[tuple[int, int]]] = {}
    change: dict[tuple[str, int, int], str] = {}
    olds: set[Key] = set()
    news: set[Key] = set()
    unlabelled = 0
    for r in rows:
        if r["pair"] not in pairs:
            continue
        p = r["pair"]
        o = int(r["old_idx"]) if r["old_idx"] != "" else None
        n = int(r["new_idx"]) if r["new_idx"] != "" else None
        if o is not None:
            olds.add((p, str(o)))
        if n is not None:
            news.add((p, str(n)))
        g = (r.get("gold_partner") or "").strip().lower()
        if not g:
            unlabelled += 1
            continue
        pair_on: tuple[int, int] | None = None
        if g == "ok" and o is not None and n is not None:
            pair_on = (o, n)
        elif g.startswith("old:") and n is not None:
            pair_on = (int(g[4:]), n)
        elif g.startswith("new:") and o is not None:
            pair_on = (o, int(g[4:]))
        if pair_on is not None:
            links.setdefault(p, set()).add(pair_on)
            label = (r.get("gold_change") or "").strip().lower()
            if label:
                change[(p, *pair_on)] = label
    matched_old = {(p, str(o)) for p, ls in links.items() for o, _ in ls}
    matched_new = {(p, str(n)) for p, ls in links.items() for _, n in ls}
    changed = {(p, str(n)) for (p, _, n), lab in change.items() if lab == "material"}
    return RiskGold(news - matched_new, olds - matched_old, changed, news, olds, unlabelled)


def score_risk_sets(gold: RiskGold, pred: dict[str, set[Key]]) -> dict[str, Any]:
    matched_new = gold.new_items - gold.added
    return {
        "risk_added": prf(gold.added, pred["added"], gold.new_items),
        "risk_removed": prf(gold.removed, pred["removed"], gold.old_items),
        "risk_changed": prf(gold.changed, pred["changed"], matched_new),
        "unlabelled_lines": gold.unlabelled,
    }


def risk_predictions(
    s: Any, pairs: list[str], deps: Any, match_cfg: dict[str, Any] | None = None
) -> dict[str, set[Key]]:
    """Detector output on the risk pairs: added/removed/changed item indices (paid: the
    classifier calls Haiku on low-similarity matched pairs; cached on disk)."""
    from tieout.changes.risk import (
        classify_matches,
        embed_items,
        load_label_cache,
        match_items,
        save_label_cache,
    )
    from tieout.evals.changes import risk_pair_items

    out: dict[str, set[Key]] = {"added": set(), "removed": set(), "changed": set()}
    cache = load_label_cache()
    for pid in pairs:
        old, new = risk_pair_items(s, pid)
        ms = match_items(old, new, embed_items(old + new, deps.embedder, deps.meter), match_cfg)
        classify_matches(ms, deps.llm, deps.meter, deps.model, match_cfg, cache)
        for m in ms:
            if m.change_type == "risk_added" and m.new:
                out["added"].add((pid, str(m.new.idx)))
            elif m.change_type == "risk_removed" and m.old:
                out["removed"].add((pid, str(m.old.idx)))
            elif m.change_type == "risk_changed" and m.new:
                out["changed"].add((pid, str(m.new.idx)))
    save_label_cache(cache)
    return out


def score_risk(
    s: Any, split: str, deps: Any, match_cfg: dict[str, Any] | None = None
) -> dict[str, Any]:
    pairs = load_split()[split]["risk_pairs"]
    with RISK_SHEET.open() as fh:
        rows = list(csv.DictReader(fh))
    return score_risk_sets(risk_gold(rows, set(pairs)), risk_predictions(s, pairs, deps, match_cfg))


# --- logging ---------------------------------------------------------------------------


def log_run(
    name: str,
    split: str,
    metrics: dict[str, Any],
    cfg: dict[str, Any],
    cost: float,
    eval_set: str = "changes",
) -> int:
    from tieout.db import EvalRunRow, session_factory
    from tieout.evals.run import RUNS_LOG, git_sha

    sha = git_sha()
    clean = json.loads(json.dumps(metrics, default=str).replace("NaN", "null"))
    with session_factory()() as s:
        row = EvalRunRow(
            git_sha=sha, config=cfg, eval_set=eval_set, split=split, metrics=clean, cost_usd=cost
        )
        s.add(row)
        s.commit()
        rid = row.id
    rec = {
        "created_at": datetime.now(UTC).isoformat(),
        "git_sha": sha,
        "name": name,
        "eval_set": eval_set,
        "split": split,
        "split_sha256": file_sha256(),
        "config": cfg,
        "metrics": clean,
        "run_id": rid,
    }
    with RUNS_LOG.open("a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rid


def main() -> None:
    import argparse

    from tieout.db import session_factory

    ap = argparse.ArgumentParser(description="score change detection (ADR 0035)")
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--risk", action="store_true", help="also score risk factors (paid, cached)")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args()
    rule = dict(DEFAULT_MATERIALITY)
    cfg: dict[str, Any] = {"materiality": rule}
    cost = 0.0
    with session_factory()() as s:
        m = score_numeric(s, a.split, rule)
        if a.risk:
            from tieout.changes.report import RiskDeps
            from tieout.changes.risk import DEFAULT_MATCH
            from tieout.config import get_settings
            from tieout.index.embeddings import Embedder
            from tieout.llm.anthropic_provider import AnthropicProvider
            from tieout.llm.base import CostMeter

            meter = CostMeter()
            model = get_settings().generation_model
            deps = RiskDeps(Embedder(), AnthropicProvider(), meter, model)
            m["risk"] = score_risk(s, a.split, deps)
            cfg["risk_match"] = dict(DEFAULT_MATCH) | {"classifier_model": model}
            cost = meter.total_usd()
    if m["unlabelled_rows"]:
        print(f"warning: {m['unlabelled_rows']} numeric rows not labelled yet (skipped)")
    print(json.dumps(m, indent=1, default=str))
    if not a.no_log and m["labelled_rows"]:
        rid = log_run("change-detection", a.split, m, cfg, cost)
        print(f"logged run {rid}")


if __name__ == "__main__":
    main()
