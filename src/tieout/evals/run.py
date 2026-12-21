"""Run an eval: `uv run python -m tieout.evals.run --config configs/naive.yaml --split dev`.

Builds the index if needed, answers every question in the split, scores
retrieval / numeric match / judge correctness / cost / latency, logs the run to
the eval_runs table and to evals/runs.jsonl (committed), and writes per-question
results to data/derived/eval_runs/ (gitignored).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from tieout.config import DERIVED_DIR, EVALS_DIR, REPO_ROOT, get_settings
from tieout.db import EvalRunRow, session_factory
from tieout.evals import metrics as M
from tieout.evals.faithfulness import FAITH_CONTEXT, context_text, faithfulness
from tieout.evals.financebench import Question, load_questions
from tieout.evals.judge import judge
from tieout.evals.split import SPLIT_FILE, file_sha256, load_split
from tieout.index import naive as naive_index
from tieout.index import structured as structured_index
from tieout.index.embeddings import Embedder
from tieout.llm.anthropic_provider import AnthropicProvider
from tieout.llm.base import CostMeter
from tieout.pipelines.agent import AgentPipeline
from tieout.pipelines.chat import ChatPipeline
from tieout.pipelines.naive import NaivePipeline
from tieout.pipelines.rag import RagPipeline
from tieout.pipelines.verified import VerifiedPipeline

KS = (1, 3, 5)
PIPELINES: dict[str, Any] = {
    "naive": NaivePipeline,
    "rag": RagPipeline,
    "verified": VerifiedPipeline,
    "agent": AgentPipeline,
    "chat": ChatPipeline,
}
DRAFT_KEY = "numeric_match_draft"  # same metric on the pre-verifier draft (stage 3)
FAITH_KEYS = ("faithfulness", "faithfulness_draft")  # OPEN_QUESTIONS #20, opt-in


def build_index(cfg: dict[str, Any], meter: CostMeter) -> dict[str, int]:
    """Build (or reuse) the config's index version. Paid: embeds any missing chunks."""
    ic = dict(cfg["index"])
    builder = ic.pop("builder", "naive")
    if builder == "naive":
        return naive_index.build(cfg["index_version"], ic["size"], ic["overlap"], meter=meter)
    if builder == "structured":
        ic.pop("parser", None)
        return structured_index.build(
            cfg["index_version"], structured_index.ChunkingConfig(**ic), meter=meter
        )
    raise SystemExit(f"unknown index builder {builder!r}")


RUNS_LOG = EVALS_DIR / "runs.jsonl"


def git_sha() -> str:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "src", "configs"], cwd=REPO_ROOT, text=True
        )
        return sha + ("-dirty" if dirty.strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def score_question(q: Question, answer: str, pages: list[M.Page]) -> dict[str, Any]:
    gold = {(e.doc_name, e.page) for e in q.evidence}
    r: dict[str, Any] = {}
    if not gold:  # municipal numeric items have no gold pages (ADR 0066): no page metrics
        for k in KS:
            for m in ("doc_recall", "page_recall", "precision", "ndcg"):
                r[f"{m}@{k}"] = None
        r["mrr"] = None
        r["numeric_applicable"] = M.numeric_applicable(q.answer)
        r["numeric_match"] = M.numeric_match(answer, q.answer) if r["numeric_applicable"] else None
        return r
    for k in KS:
        r[f"doc_recall@{k}"] = M.doc_recall_at_k(pages, gold, k)
        r[f"page_recall@{k}"] = M.page_recall_at_k(pages, gold, k)
        r[f"precision@{k}"] = M.precision_at_k(pages, gold, k)
        r[f"ndcg@{k}"] = M.ndcg_at_k(pages, gold, k)
    r["mrr"] = M.mrr(pages, gold)
    r["numeric_applicable"] = M.numeric_applicable(q.answer)
    r["numeric_match"] = M.numeric_match(answer, q.answer) if r["numeric_applicable"] else None
    return r


def aggregate(rows: list[dict[str, Any]], meter: CostMeter) -> dict[str, Any]:
    n = len(rows)
    out: dict[str, Any] = {"n": n}
    skip = ("numeric_applicable", "numeric_match", DRAFT_KEY, *FAITH_KEYS)
    keys = [k for k in rows[0]["scores"] if k not in skip]
    for k in keys:
        vals = [r["scores"][k] for r in rows if r["scores"][k] is not None]
        out[k] = sum(vals) / len(vals) if vals else None
    pr5 = [r["scores"]["page_recall@5"] for r in rows if r["scores"]["page_recall@5"] is not None]
    out["page_n"] = len(pr5)  # questions with gold pages (all of FinanceBench)
    out["page_recall@5_ci95"] = M.bootstrap_ci(pr5) if pr5 else None

    num = [r["scores"]["numeric_match"] for r in rows if r["scores"]["numeric_applicable"]]
    out["numeric_n"] = len(num)
    out["numeric_match"] = sum(num) / len(num) if num else None
    out["numeric_match_ci95"] = M.bootstrap_ci([float(x) for x in num]) if num else None
    draft = [
        r["scores"][DRAFT_KEY]
        for r in rows
        if r["scores"]["numeric_applicable"] and r["scores"].get(DRAFT_KEY) is not None
    ]
    if draft:  # numeric match before the verifier, from the same run
        out["numeric_match_before_verifier"] = sum(draft) / len(draft)
        out["numeric_match_before_verifier_n"] = len(draft)

    for fk in FAITH_KEYS:
        vals = [r["scores"][fk] for r in rows if r["scores"].get(fk) is not None]
        if vals:
            out[fk] = sum(vals) / len(vals)
            out[f"{fk}_n"] = len(vals)

    verdicts = [r["verdict"] for r in rows]
    judged = [v for v in verdicts if v is not None]
    if all(r.get("retrieval_only") for r in rows):  # no judge ran (ADR 0030)
        out.update(correct=None, correct_ci95=None, abstained=None, judge_failures=0)
    else:
        out["judge_failures"] = n - len(judged)
        out["correct"] = sum(v == "correct" for v in verdicts) / n
        out["correct_ci95"] = M.bootstrap_ci([float(v == "correct") for v in verdicts])
        out["abstained"] = sum(v == "abstained" for v in verdicts) / n

    lat = [r["latency_s"] for r in rows]
    out["latency_p50_s"] = M.percentile(lat, 50)
    out["latency_p95_s"] = M.percentile(lat, 95)
    per_q_stages = ("embed_query", "generate")
    out["usd_per_query"] = sum(meter.total_usd(s) for s in per_q_stages) / n
    # every pipeline-side call (route, verifier, transforms too); judge and index excluded
    pipeline_stages = [
        s for s in meter.by_stage if s not in ("judge", "judge_faithfulness", "embed_index")
    ]
    out["usd_per_query_all"] = sum(meter.total_usd(s) for s in pipeline_stages) / n
    out["usd_judge_total"] = meter.total_usd("judge") + meter.total_usd("judge_faithfulness")
    out["usd_index_build"] = meter.total_usd("embed_index")
    out["usd_total"] = meter.total_usd()
    out["cost_by_stage"] = meter.summary()
    return out


def eval_set_questions(eval_set: str) -> tuple[list[Question], Path]:
    """(questions, locked split file) of an eval set."""
    if eval_set == "financebench":
        return load_questions(), SPLIT_FILE
    if eval_set == "municipal":
        from tieout.evals import municipal

        if not municipal.SPLIT_FILE.exists():
            raise SystemExit("municipal split not written yet")
        return municipal.load_questions(), municipal.SPLIT_FILE
    raise SystemExit(f"unknown eval set {eval_set!r}")


def run(
    config_path: Path,
    split: str,
    limit: int | None,
    workers: int,
    with_faithfulness: bool = True,
    retrieval_only: bool = False,
    eval_set: str = "financebench",
) -> dict[str, Any]:
    cfg = yaml.safe_load(config_path.read_text())
    if not with_faithfulness and cfg.get("judge", {}).get("faithfulness"):
        cfg["judge"]["faithfulness"] = False  # --no-faithfulness; the logged config shows it
    if cfg.get("judge", {}).get("faithfulness"):
        cfg["judge"]["faithfulness_context"] = FAITH_CONTEXT  # ADR 0070, logged with the run
    if retrieval_only:  # ADR 0030: no generation, no judge; the logged config shows it
        cfg["eval"] = {"retrieval_only": True}
        cfg.setdefault("judge", {})["faithfulness"] = False
    settings = get_settings()
    meter = CostMeter()
    if cfg["pipeline"] not in PIPELINES:
        raise SystemExit(f"unknown pipeline {cfg['pipeline']!r}")
    build_stats = build_index(cfg, meter)

    questions, split_file = eval_set_questions(eval_set)
    ids = set(load_split(split_file)[split])
    qs = [q for q in questions if q.id in ids]
    qs.sort(key=lambda q: q.id)
    if limit:
        qs = qs[:limit]

    llm = AnthropicProvider()
    pipe = PIPELINES[cfg["pipeline"]](cfg, llm, Embedder(), meter)
    if retrieval_only and not hasattr(pipe, "retrieve_only"):
        raise SystemExit(f"pipeline {cfg['pipeline']!r} has no retrieval-only mode")
    jc = cfg["judge"]

    def one(q: Question) -> dict[str, Any]:
        res = pipe.retrieve_only(q.question) if retrieval_only else pipe.run(q.question)
        # Score the top max(KS) of the ranked list, so MRR stays comparable across rows
        # even when the prompt holds more chunks.
        pages = [(c.doc_name, c.page_no) for c in res.retrieved][: max(KS)]
        verdict = None
        if not retrieval_only:
            verdict, ju = judge(
                llm,
                jc["model"],
                q.question,
                q.answer,
                q.justification,
                res.answer,
                jc.get("effort"),
            )
            meter.add("judge", ju)
        scores = score_question(q, res.answer, pages)
        if retrieval_only:
            scores["numeric_applicable"], scores["numeric_match"] = False, None
        if "draft" in res.info and scores["numeric_applicable"]:
            scores[DRAFT_KEY] = M.numeric_match(res.info["draft"], q.answer)
        if jc.get("faithfulness"):
            ctx = context_text(res.retrieved, res.info)
            two = res.info.get("draft") not in (None, res.answer)  # a 2nd call reuses ctx
            fa, _, fu = faithfulness(llm, jc["model"], res.answer, ctx, jc.get("effort"), two)
            meter.add("judge_faithfulness", fu)
            scores["faithfulness"] = fa
            draft = res.info.get("draft")
            if draft is not None:
                if draft == res.answer:
                    scores["faithfulness_draft"] = fa
                else:
                    fd, _, fu2 = faithfulness(llm, jc["model"], draft, ctx, jc.get("effort"), True)
                    meter.add("judge_faithfulness", fu2)
                    scores["faithfulness_draft"] = fd
        return {
            "id": q.id,
            "question_type": q.question_type,
            "question": q.question,
            "gold": q.answer,
            "answer": res.answer,
            "refused": res.refused,
            "retrieved": [asdict(c) | {"content": c.content[:300]} for c in res.retrieved],
            "gold_pages": [[e.doc_name, e.page] for e in q.evidence],
            "scores": scores,
            "verdict": verdict.verdict if verdict else None,
            "verdict_reason": verdict.reason if verdict else None,
            "latency_s": res.latency_s,
            "stage_latency_s": res.stage_latency_s,
            "info": res.info,
            "retrieval_only": retrieval_only,
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(one, qs))

    agg = aggregate(rows, meter)
    by_type = {}
    for t in sorted({r["question_type"] for r in rows}):
        sub = [r for r in rows if r["question_type"] == t]
        pr = [r["scores"]["page_recall@5"] for r in sub if r["scores"]["page_recall@5"] is not None]
        by_type[t] = {
            "n": len(sub),
            "page_recall@5": sum(pr) / len(pr) if pr else None,
            "correct": (
                None if retrieval_only else sum(r["verdict"] == "correct" for r in sub) / len(sub)
            ),
        }
    agg["by_question_type"] = by_type

    sha = git_sha()
    record = {
        "created_at": datetime.now(UTC).isoformat(),
        "git_sha": sha,
        "name": cfg["name"],
        "eval_set": eval_set,
        "split": split,
        "split_sha256": file_sha256(split_file),
        "limit": limit,
        "config": cfg,
        "models": {
            "generation": cfg["generation"]["model"],
            "judge": jc["model"],
            "embedding": settings.embedding_model,
        },
        "index_build": build_stats,
        "metrics": agg,
    }
    with session_factory()() as s:
        row = EvalRunRow(
            git_sha=sha,
            config=cfg,
            eval_set=eval_set,
            split=split,
            metrics=agg | {"limit": limit},
            cost_usd=agg["usd_total"],
        )
        s.add(row)
        s.commit()
        record["run_id"] = row.id

    out_dir = DERIVED_DIR / "eval_runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    detail = out_dir / f"run_{record['run_id']}_{cfg['name']}_{split}.jsonl"
    detail.write_text("".join(json.dumps(r) + "\n" for r in rows))
    record["detail_file"] = str(detail.relative_to(REPO_ROOT))
    with RUNS_LOG.open("a") as f:
        f.write(json.dumps(record) + "\n")
    return record


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path, required=True)
    p.add_argument(
        "--set", dest="eval_set", choices=["financebench", "municipal"], default="financebench"
    )
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--limit", type=int, default=None, help="first N questions (smoke tests)")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument(
        "--no-faithfulness", action="store_true", help="skip the Sonnet faithfulness judge"
    )
    p.add_argument(
        "--retrieval-only",
        action="store_true",
        help="retrieval metrics only: no generation, no judge (dev tuning, ADR 0030)",
    )
    a = p.parse_args(argv)
    if a.split == "test" and a.limit:
        sys.exit("test runs are full runs only")
    if a.split == "test" and a.retrieval_only:
        sys.exit("retrieval-only runs are for dev tuning")
    rec = run(
        a.config,
        a.split,
        a.limit,
        a.workers,
        not a.no_faithfulness,
        a.retrieval_only,
        a.eval_set,
    )
    m = rec["metrics"]
    show = [
        "n",
        "doc_recall@5",
        "page_recall@5",
        "page_recall@5_ci95",
        "mrr",
        "ndcg@5",
        "numeric_n",
        "numeric_match",
        "numeric_match_before_verifier",
        "faithfulness",
        "faithfulness_draft",
        "correct",
        "correct_ci95",
        "abstained",
        "usd_per_query",
        "usd_per_query_all",
        "usd_total",
        "latency_p50_s",
        "latency_p95_s",
        "judge_failures",
    ]
    print(
        json.dumps(
            {"run_id": rec["run_id"], "git_sha": rec["git_sha"]} | {k: m.get(k) for k in show},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
