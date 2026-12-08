"""FinanceBench open-source set: download, load, and usability check.

Raw files are immutable: downloads go to data/raw/financebench/ with a manifest
recording source URL, retrieval date and SHA-256 for every file.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from tieout.config import RAW_DIR

FB_DIR = RAW_DIR / "financebench"
PDF_DIR = FB_DIR / "pdfs"
MANIFEST = FB_DIR / "manifest.json"
REPO_RAW = "https://raw.githubusercontent.com/patronus-ai/financebench/main"
QUESTIONS_FILE = "financebench_open_source.jsonl"
DOCINFO_FILE = "financebench_document_information.jsonl"


@dataclass(frozen=True)
class Evidence:
    doc_name: str
    page: int  # 0-based page index, as published (verified by check_usable)
    text: str
    full_page: str


@dataclass(frozen=True)
class Question:
    id: str
    company: str
    doc_name: str
    question_type: str
    question_reasoning: str | None
    question: str
    answer: str
    justification: str | None
    evidence: tuple[Evidence, ...]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def load_questions(fb_dir: Path = FB_DIR) -> list[Question]:
    out = []
    for r in _read_jsonl(fb_dir / QUESTIONS_FILE):
        ev = tuple(
            Evidence(
                doc_name=e["doc_name"],
                page=int(e["evidence_page_num"]),
                text=e["evidence_text"],
                full_page=e.get("evidence_text_full_page") or "",
            )
            for e in r["evidence"]
        )
        out.append(
            Question(
                id=r["financebench_id"],
                company=r["company"],
                doc_name=r["doc_name"],
                question_type=r["question_type"],
                question_reasoning=r.get("question_reasoning"),
                question=r["question"],
                answer=r["answer"],
                justification=r.get("justification"),
                evidence=ev,
            )
        )
    return out


def load_doc_info(fb_dir: Path = FB_DIR) -> dict[str, dict[str, Any]]:
    return {d["doc_name"]: d for d in _read_jsonl(fb_dir / DOCINFO_FILE)}


def needed_docs(questions: list[Question]) -> set[str]:
    names = {q.doc_name for q in questions}
    names |= {e.doc_name for q in questions for e in q.evidence}
    return names


def download(max_workers: int = 6) -> dict[str, Any]:
    """Download the question/doc metadata and the PDFs the questions reference.

    Skips files already present (raw files are never overwritten).
    """
    FB_DIR.mkdir(parents=True, exist_ok=True)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    files = manifest.setdefault("files", {})
    manifest["source"] = "https://github.com/patronus-ai/financebench"
    manifest["license"] = "CC-BY-NC-4.0"

    def fetch(rel: str, url: str, client: httpx.Client) -> tuple[str, dict[str, Any]]:
        dest = FB_DIR / rel
        if not dest.exists():
            tmp = dest.with_suffix(dest.suffix + ".part")
            with client.stream("GET", url) as r:
                r.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
            tmp.rename(dest)
        prev = files.get(rel, {})
        return rel, {
            "url": url,
            "retrieved_at": prev.get("retrieved_at") or datetime.now(UTC).isoformat(),
            "sha256": _sha256(dest),
            "bytes": dest.stat().st_size,
        }

    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for name in (QUESTIONS_FILE, DOCINFO_FILE):
            rel, meta = fetch(name, f"{REPO_RAW}/data/{name}", client)
            files[rel] = meta
        docs = sorted(needed_docs(load_questions()))
        jobs = [(f"pdfs/{d}.pdf", f"{REPO_RAW}/pdfs/{d}.pdf") for d in docs]
        errors: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(fetch, rel, url, client): rel for rel, url in jobs}
            for fut, rel in futs.items():
                try:
                    r, meta = fut.result()
                    files[r] = meta
                except httpx.HTTPError as e:
                    errors[rel] = str(e)
    manifest["download_errors"] = errors
    MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return manifest


if __name__ == "__main__":
    m = download()
    n_pdf = sum(1 for k in m["files"] if k.startswith("pdfs/"))
    print(f"pdfs: {n_pdf}, errors: {len(m['download_errors'])}")
    for k, v in m["download_errors"].items():
        print(" ", k, v)
