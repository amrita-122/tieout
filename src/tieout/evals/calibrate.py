"""Judge calibration (TASKS.md › Stage 3): the user hand-labels 30 answers; report agreement.

  prepare  pick 30 dev answers (seeded; one per question; stratified by the judge's
           verdict so incorrect answers are not drowned out) and write a blind sheet,
           `evals/judge_calibration/labels.csv`, with an empty `label` column. The
           judge's verdicts go to `data/derived/calibration/judge_key.json`
           (gitignored), so labelling stays blind.
  score    read the filled sheet and report agreement, Cohen's kappa and the
           confusion matrix; writes `evals/judge_calibration/RESULTS.md`.

Dev split only: test answers are never inspected while tuning.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from typing import Any

from tieout.config import REPO_ROOT

RUNS_DIR = REPO_ROOT / "data" / "derived" / "eval_runs"
SHEET = REPO_ROOT / "evals" / "judge_calibration" / "labels.csv"
KEY = REPO_ROOT / "data" / "derived" / "calibration" / "judge_key.json"
RESULTS = SHEET.with_name("RESULTS.md")
LABELS = ("correct", "incorrect", "abstained")
SOURCE_RUNS = ("run_2_naive_dev.jsonl", "run_5_struct_dev.jsonl")
QUOTA = {"incorrect": 10, "correct": 10, "abstained": 10}


def prepare(seed: int = 7, runs: tuple[str, ...] = SOURCE_RUNS) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name in runs:
        assert "_dev" in name, "calibration uses dev answers only"
        for line in (RUNS_DIR / name).read_text().splitlines():
            r = json.loads(line)
            if r.get("verdict") in LABELS:
                rows.append({**r, "run": name.removesuffix(".jsonl")})
    rng = random.Random(seed)
    rng.shuffle(rows)
    picked: list[dict[str, Any]] = []
    seen: set[str] = set()
    need = dict(QUOTA)
    for r in rows:
        v = r["verdict"]
        if need.get(v, 0) > 0 and r["id"] not in seen:
            picked.append(r)
            seen.add(r["id"])
            need[v] -= 1
    # top up from any verdict if a stratum ran short (keeps n = 30)
    for r in rows:
        if len(picked) >= sum(QUOTA.values()):
            break
        if r["id"] not in seen:
            picked.append(r)
            seen.add(r["id"])
    rng.shuffle(picked)
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    with SHEET.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["n", "run", "id", "question", "gold_answer", "candidate_answer", "label", "note"]
        )
        for i, r in enumerate(picked, 1):
            w.writerow([i, r["run"], r["id"], r["question"], r["gold"], r["answer"], "", ""])
    KEY.parent.mkdir(parents=True, exist_ok=True)
    KEY.write_text(json.dumps({f"{r['run']}:{r['id']}": r["verdict"] for r in picked}, indent=1))
    return picked


def kappa(pairs: list[tuple[str, str]]) -> float:
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def score() -> dict[str, Any]:
    key = json.loads(KEY.read_text())
    pairs: list[tuple[str, str]] = []  # (human, judge)
    missing = 0
    with SHEET.open(newline="", encoding="utf-8-sig") as f:
        lines = f.read().splitlines(keepends=True)
    while lines and not lines[0].startswith("n,"):
        lines.pop(0)  # spreadsheet apps may add a sheet-name line above the header
    if not lines:
        raise SystemExit(f"{SHEET}: header row not found")
    for r in csv.DictReader(lines):
        label = (r["label"] or "").strip().lower()
        if label not in LABELS:
            missing += 1
            continue
        pairs.append((label, key[f"{r['run']}:{r['id']}"]))
    if not pairs:
        raise SystemExit("no labels yet: fill the `label` column (correct/incorrect/abstained)")
    agree = sum(a == b for a, b in pairs) / len(pairs)
    conf = Counter(pairs)
    out = {"n": len(pairs), "unlabelled": missing, "agreement": agree, "kappa": kappa(pairs)}
    lines = [
        "# Judge calibration (dev, hand labels vs Sonnet 5.5 judge)",
        "",
        f"n = {len(pairs)} labelled ({missing} unlabelled). Agreement **{agree:.1%}**, "
        f"Cohen's kappa {out['kappa']:.2f}.",
        "",
        "| human ↓ / judge → | " + " | ".join(LABELS) + " |",
        "| --- | " + " | ".join("---" for _ in LABELS) + " |",
    ]
    for h in LABELS:
        lines.append(f"| {h} | " + " | ".join(str(conf[(h, j)]) for j in LABELS) + " |")
    RESULTS.write_text("\n".join(lines) + "\n")
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("cmd", choices=["prepare", "score"])
    a = p.parse_args(argv)
    if a.cmd == "prepare":
        picked = prepare()
        print(f"wrote {SHEET} ({len(picked)} answers); judge key in {KEY}")
    else:
        print(json.dumps(score(), indent=2))


if __name__ == "__main__":
    main()
