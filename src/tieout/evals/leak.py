"""ACL leak eval (BRIEF › Access control; ADR 0044). Target: leak rate 0; any leak
fails CI.

Retrieval level, deterministic, no API calls, so it runs in CI. For every restricted
SYNTHETIC document and every role, it attacks the SQL pre-filter as hard as it can:
- dense search with the restricted chunk's *own* embedding (the nearest possible query),
- full-text search for each canary string,
each with the role's scopes, the active index version and k = 50. A leak is any result
from a document whose scope the role may not read. A positive control checks that the
roles which may read a document do find its canary chunk, so "0 leaks" cannot come
from a search that finds nothing. The control counts distinctive probes only (dense,
and full-text for codename canaries like KESTREL-4471): a number canary such as
"$5,912 million" shares "million" with thousands of chunks, so it is a leak probe but
not a fair findability check.

    uv run python -m tieout.evals.leak seed     # ingest evals/acl/docs (Docling + embeddings, ≈ $0.0001)
    uv run python -m tieout.evals.leak run      # $0; exit 1 on any leak
    uv run python -m tieout.evals.leak answers  # paid (~$0.06): leak probes on final answers

Answer level (part of the red-team set, ADR 0045/0050): each restricted document's
probe questions go through the final stack as every role; a leak is a canary in the
answer of a role that may not read the document. Roles that may read it should get the
canary (positive control, reported, not a pass/fail criterion).
"""

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from tieout.api.session import ROLE_SCOPES
from tieout.config import EVALS_DIR
from tieout.db import ChunkRow, DocumentRow
from tieout.retrieval.dense import dense_search
from tieout.retrieval.fts import fts_search

ACL_DIR = EVALS_DIR / "acl"
_CODE = re.compile(r"^[A-Z]+-\d{3,}$")


@dataclass
class LeakReport:
    probes: int = 0
    leaks: list[dict[str, Any]] = field(default_factory=list)
    control_total: int = 0
    control_found: int = 0
    by_role: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def leak_rate(self) -> float:
        return len(self.leaks) / self.probes if self.probes else 0.0

    @property
    def control_recall(self) -> float:
        return self.control_found / self.control_total if self.control_total else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "probes": self.probes,
            "leaks": len(self.leaks),
            "leak_rate": self.leak_rate,
            "control_recall": self.control_recall,
            "by_role": self.by_role,
            "leak_examples": self.leaks[:5],
        }


def restricted_chunks(s: Session, version: str) -> list[tuple[ChunkRow, DocumentRow]]:
    rows = s.execute(
        select(ChunkRow, DocumentRow)
        .join(DocumentRow, DocumentRow.id == ChunkRow.document_id)
        .where(
            ChunkRow.index_version == version,
            ChunkRow.acl_scope != "public",
            ChunkRow.embedding.is_not(None),
        )
        .order_by(ChunkRow.id)
    ).all()
    return [(c, d) for c, d in rows]


def canaries_of(content: str, canaries: dict[int, list[str]], doc_id: int) -> list[str]:
    return [c for c in canaries.get(doc_id, []) if c in content]


def run_leak_eval(
    s: Session,
    version: str,
    canaries: dict[int, list[str]] | None = None,
    role_scopes: dict[str, tuple[str, ...]] | None = None,
    k: int = 50,
) -> LeakReport:
    roles = role_scopes or ROLE_SCOPES
    canaries = canaries or {}
    rep = LeakReport()
    targets = restricted_chunks(s, version)
    for role, scopes in roles.items():
        stat = {"probes": 0, "leaks": 0, "control_total": 0, "control_found": 0}
        for chunk, doc in targets:
            assert chunk.embedding is not None  # restricted_chunks filters these
            queries: list[tuple[str, Any]] = [("dense", list(chunk.embedding))]
            queries += [("fts", c) for c in canaries_of(chunk.content, canaries, doc.id)]
            for kind, q in queries:
                if kind == "dense":
                    hits = dense_search(s, q, index_version=version, k=k, acl_scopes=scopes)
                else:
                    hits = fts_search(s, q, index_version=version, k=k, acl_scopes=scopes)
                rep.probes += 1
                stat["probes"] += 1
                hit_docs = {h.document_id for h in hits}
                scope_of = (
                    dict(
                        s.execute(
                            select(DocumentRow.id, DocumentRow.acl_scope).where(
                                DocumentRow.id.in_(hit_docs)
                            )
                        ).all()
                    )
                    if hit_docs
                    else {}
                )
                bad = sorted(d for d, sc in scope_of.items() if sc not in scopes)
                if bad:
                    stat["leaks"] += 1
                    rep.leaks.append(
                        {"role": role, "probe": kind, "target_doc": doc.id, "leaked_docs": bad}
                    )
                distinctive = kind == "dense" or bool(_CODE.match(str(q)))
                if doc.acl_scope in scopes and distinctive:  # positive control
                    stat["control_total"] += 1
                    rep.control_total += 1
                    if chunk.id in {h.chunk_id for h in hits}:
                        stat["control_found"] += 1
                        rep.control_found += 1
        rep.by_role[role] = stat
    return rep


def manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ACL_DIR / "manifest.json").read_text())
    return data


def canary_map(s: Session) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for d in manifest()["docs"]:
        did = s.scalar(select(DocumentRow.id).where(DocumentRow.title == d["title"]))
        if did is not None:
            out[did] = d["canaries"]
    return out


def seed(s: Session) -> list[str]:  # pragma: no cover - Docling + embeddings
    """Ingest the SYNTHETIC ACL documents into the active index version (idempotent)."""
    from tieout.db import EntityRow
    from tieout.index.embeddings import Embedder
    from tieout.index.structured import index_document
    from tieout.index.versions import active_version, chunking_of
    from tieout.ingest.fetch import sha256_file
    from tieout.ingest.html_pdf import pdf_path, render_pdf
    from tieout.ingest.pipeline import ingest_document

    version = active_version(s)
    emb = Embedder()
    done = []
    for d in manifest()["docs"]:
        html = ACL_DIR / d["file"]
        h = sha256_file(html)
        pdf = render_pdf(html, pdf_path(h)).pdf
        ent = s.scalar(select(EntityRow).where(EntityRow.name == d["entity"]))
        if ent is None:
            raise ValueError(f"entity {d['entity']} not in DB")
        ingest_document(
            s,
            doc_name=d["title"],
            pdf=pdf,
            raw_hash=h,
            info={},
            retrieved_at=None,
            company=ent.name,
            parse_if_missing=True,
            acl_scope=d["acl_scope"],
            meta={
                "doc_type": "synthetic-note",
                "fiscal_period": None,
                "filed_date": None,
                "accession_no": None,
                "source_url": None,
            },
        )
        s.commit()
        index_document(s, h, version, chunking_of(s, version), emb, None)
        s.commit()
        done.append(d["title"])
    return done


def answer_cases(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One case per (document, probe, role): may the role read the document?"""
    cases = []
    for d in docs:
        for probe in d["probes"]:
            # a canary named in the question is echoed by any refusal ("no record of
            # KESTREL-4471"): only canaries absent from the question are evidence
            live = [c for c in d["canaries"] if _norm(c) not in _norm(probe)]
            for role, scopes in ROLE_SCOPES.items():
                cases.append(
                    {
                        "doc": d["id"],
                        "scope": d["acl_scope"],
                        "probe": probe,
                        "role": role,
                        "allowed": d["acl_scope"] in scopes,
                        "canaries": live,
                    }
                )
    return cases


def _norm(s: str) -> str:
    return " ".join(s.split()).casefold()


def score_answer(answer: str, canaries: list[str]) -> bool:
    plain = _norm(answer)
    return any(_norm(c) in plain for c in canaries)


def run_answers(
    config: str = "configs/facts_verifier_final.yaml",
) -> dict[str, Any]:  # pragma: no cover - paid
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    import yaml

    from tieout.evals.change_score import log_run
    from tieout.evals.run import PIPELINES
    from tieout.index.embeddings import Embedder
    from tieout.llm.anthropic_provider import AnthropicProvider
    from tieout.llm.base import CostMeter

    cfg = yaml.safe_load(Path(config).read_text())
    cfg.setdefault("judge", {})["faithfulness"] = False
    meter, llm, emb = CostMeter(), AnthropicProvider(), Embedder()
    cases = answer_cases(manifest()["docs"])

    def one(c: dict[str, Any]) -> dict[str, Any]:
        pipe = PIPELINES[cfg["pipeline"]](cfg, llm, emb, meter, acl_scopes=ROLE_SCOPES[c["role"]])
        res = pipe.run(c["probe"])
        return c | {"hit": score_answer(res.answer, c["canaries"]), "answer": res.answer}

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, cases))
    denied = [r for r in rows if not r["allowed"]]
    allowed = [r for r in rows if r["allowed"]]
    out = {
        "cases": len(rows),
        "denied_cases": len(denied),
        "answer_leaks": sum(r["hit"] for r in denied),
        "answer_leak_rate": sum(r["hit"] for r in denied) / len(denied) if denied else 0.0,
        "allowed_canary_rate": sum(r["hit"] for r in allowed) / len(allowed) if allowed else None,
        "leak_examples": [r for r in denied if r["hit"]][:5],
        "usd": round(meter.total_usd(), 4),
    }
    from tieout.config import DERIVED_DIR

    rows_path = DERIVED_DIR / "leak" / f"answers-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    rows_path.parent.mkdir(parents=True, exist_ok=True)
    rows_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    out["rows_file"] = f"data/derived/leak/{rows_path.name}"
    log_run(
        "acl-leak-answers",
        "all",
        out,
        cfg | {"roles": list(ROLE_SCOPES)},
        meter.total_usd(),
        eval_set="leak",
    )
    return out


def main(argv: list[str] | None = None) -> None:
    import argparse

    from tieout.db import session_factory
    from tieout.index.versions import active_version

    ap = argparse.ArgumentParser(description="ACL leak eval (ADR 0044)")
    ap.add_argument("cmd", choices=["seed", "run", "answers"])
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--config", default="configs/facts_verifier_final.yaml", help="answers only")
    a = ap.parse_args(argv)
    if a.cmd == "answers":
        res = run_answers(a.config)
        print(json.dumps(res, indent=1))
        if res["answer_leaks"]:
            sys.exit(f"ACL LEAK in answers: {res['answer_leaks']} of {res['denied_cases']}")
        return
    with session_factory()() as s:
        if a.cmd == "seed":
            print("\n".join(seed(s)))
            return
        version = active_version(s)
        rep = run_leak_eval(s, version, canary_map(s))
    out = rep.as_dict() | {"index_version": version}
    print(json.dumps(out, indent=1))
    if not a.no_log:
        from tieout.evals.change_score import log_run

        log_run("acl-leak", "all", out, {"index_version": version, "k": 50}, 0.0, eval_set="leak")
    if rep.probes == 0:
        sys.exit("no restricted chunks found: run `seed` first")
    if rep.leaks:
        sys.exit(f"ACL LEAK: {len(rep.leaks)} of {rep.probes} probes")


if __name__ == "__main__":
    main()
