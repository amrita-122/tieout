# TieOut

**A verified filing change monitor.** When a company (SEC 10-K / 10-Q) or an Ontario municipality publishes a new financial filing, TieOut:

1. reports **what changed** since the previous comparable filing,
2. **proves every number** against official structured data (SEC XBRL, Ontario FIR),
3. shows the **evidence page by page**.

The core rule: **code computes and verifies numbers, retrieval finds and explains evidence, and the LLM never does arithmetic.** Every technique sits behind a config toggle and is measured as its own row in an ablation table, run on a locked test split.

> **Status: work in progress** (stages 1 and 3 of 8 done, stage 2 in progress). This README describes what is built today and marks what is still planned. The full design is in [docs/BRIEF.md](docs/BRIEF.md). Live progress and the session log are in [docs/TASKS.md](docs/TASKS.md).

---

## Contents

- [Results so far](#results-so-far)
- [Architecture](#architecture)
- [How a question is answered](#how-a-question-is-answered)
- [Ingestion](#ingestion)
- [Retrieval engine](#retrieval-engine)
- [Facts and the claim verifier](#facts-and-the-claim-verifier)
- [Evaluation discipline](#evaluation-discipline)
- [Running it locally](#running-it-locally)
- [Repo layout](#repo-layout)
- [Roadmap](#roadmap)
- [Where it still fails](#where-it-still-fails)
- [Design decisions](#design-decisions)
- [Data and licences](#data-and-licences)

---

## Results so far

FinanceBench, **locked test split (n = 75)**. Brackets are bootstrap 95% CIs. "Correct" is judged by Sonnet 5.5, a judge [calibrated against 30 hand labels](evals/judge_calibration/RESULTS.md) (93.3% agreement, κ = 0.90). The full table, including dev rows, is in [evals/ABLATION.md](evals/ABLATION.md). Metric definitions are in [evals/METRICS.md](evals/METRICS.md).

| Configuration | Page R@5 | Numeric match (n=37) | Correct | Abstained | $/query | p95 latency |
| --- | --- | --- | --- | --- | --- | --- |
| Naive: fixed 512-token chunks, dense top-5 | 0.300 [0.21, 0.40] | 0.459 | 0.400 [0.29, 0.51] | — | $0.00058 | 4.8 s |
| Stage-3 base: structure chunks + context headers + citation ids | 0.380 [0.28, 0.49] | 0.378 [0.24, 0.54] | 0.387 [0.28, 0.51] | 0.453 | $0.00052 | 5.1 s |
| **+ router, facts route + calculator** | 0.407 [0.31, 0.51] | **0.676** [0.51, 0.81] | **0.707** [0.60, 0.80] | 0.120 | $0.00098 | 11.4 s |
| + claim verifier (⚠ policy B) | 0.440 [0.33, 0.55] | 0.676 → 0.676 | 0.707 [0.60, 0.80] | 0.173 | $0.00181 | 22.8 s |

What the numbers say:

- **Answering numeric questions from structured facts is the big win.** Routing numeric questions to XBRL facts plus a Python calculator, instead of reading numbers off retrieved text, raised correctness from 0.387 to 0.707. The confidence intervals don't overlap. Dev showed the same result (0.387 → 0.707).
- **The verifier adds safety, not accuracy.** It didn't change numeric match, and faithfulness went 0.897 → 0.905, which is within judge noise. What it guarantees is that no unverified number reaches the user without a ⚠. It costs about 2× in price and latency.
- **Retrieval is the remaining bottleneck.** Page recall@5 is still about 0.4. The stage-3 rows above run on the stage-2 "row 2" retrieval config and are provisional ([ADR 0022](docs/decisions/0022-stage-3-before-stage-2-retrieval-rows.md)). The verifier row will be re-run once the stage-2 retrieval rows finish.
- On dev, structure-aware chunking with context headers raised page R@5 from 0.327 to 0.493 over the naive baseline. Parent–child retrieval gave no gain.

Cost: about $0.001–0.002 per query including every LLM call. Index build is about $0.19 (embeddings). Judging 75 questions costs about $0.21, plus about $0.72 when the faithfulness judge is on.

---

## Architecture

A layered pipeline. Sources feed one ingestion worker, and everything lands in **one Postgres database** (pgvector for vectors, FTS for lexical search, plain tables for facts). Three engines read from that database: retrieval, facts/verifier and change detection. Bounded agents orchestrate the engines, and three surfaces present the results.

```mermaid
flowchart LR
    subgraph Sources
        FB[FinanceBench PDFs]
        XBRL[SEC XBRL<br/>company facts]
        EDGAR[EDGAR new filings]:::planned
        FIR[Ontario FIR]:::planned
    end

    subgraph Ingestion
        P[Docling parse<br/>+ bbox] --> C[clean · dedupe ·<br/>sections · tables]
        C --> S[injection scan<br/>+ quarantine]
    end

    subgraph Postgres["Postgres 17 + pgvector"]
        DOCS[(documents · pages<br/>chunks + vectors + tsvector)]
        FACTS[(facts<br/>concept_aliases)]
        RUNS[(eval_runs)]
    end

    subgraph Engines
        R[Retrieval engine]
        F[Facts tools<br/>get_fact · calculator]
        V[Claim verifier]
        CD[Change detection]:::planned
    end

    subgraph Surfaces
        API[FastAPI + evidence UI]:::planned
        CHAT[Chat tab]:::planned
        MCP[MCP server]:::planned
    end

    FB --> P
    S --> DOCS
    XBRL --> FACTS
    EDGAR -.-> P
    FIR -.-> FACTS
    DOCS --> R
    FACTS --> F
    R --> V
    F --> V
    DOCS --> CD
    FACTS --> CD
    V --> API
    CD -.-> API
    V -.-> CHAT
    V -.-> MCP

    classDef planned stroke-dasharray: 5 5,color:#888
```

Dashed boxes are planned. Status per component:

| Component | Status | Code |
| --- | --- | --- |
| Eval harness (metrics, judge, splits, run logging) | ✅ built | `src/tieout/evals/` |
| LLM provider interface (Anthropic, with cost accounting) | ✅ built | `src/tieout/llm/` |
| Ingestion (fetch, Docling parse, clean, tables, scan) | ✅ built | `src/tieout/ingest/` |
| Indexing (naive + structure-aware, embeddings) | ✅ built | `src/tieout/index/` |
| Retrieval engine | 🟡 code written, ablation rows being measured | `src/tieout/retrieval/` |
| Facts (XBRL loader, alias map, periods, `get_fact`, calculator) | ✅ built | `src/tieout/facts/` |
| Router + claim verifier + output contract | ✅ built | `src/tieout/pipelines/`, `src/tieout/verify/` |
| Change detection, investigator agent, evidence UI | ⏳ stage 4 | — |
| Production layer (EDGAR polling, ACL, red team, cache, tracing, CI gate) | ⏳ stage 5 | — |
| Chat agent + MCP server | ⏳ stage 6 | — |
| Municipal (Ontario FIR) | ⏳ stage 7 | — |
| Deploy (Render, then AWS) | ⏳ stage 8 | — |

---

## How a question is answered

The `verified` pipeline ([`pipelines/verified.py`](src/tieout/pipelines/verified.py)) runs these steps for each question:

```mermaid
flowchart TD
    Q[Question] --> RT{Router<br/>one Haiku call →<br/>validated plan}
    RT -->|advice| REF[Refuse]
    RT -->|out of scope| ABS1[Abstain]
    RT -->|numeric| GF[get_fact × n<br/>value + provenance]
    GF --> CALC[calculator<br/>Python, returns formula]
    RT -->|narrative| RET[Retrieval]
    RT -->|multi-period / entity| DEC[Decompose] --> GF & RET
    CALC --> CTX[Context: facts block F#<br/>+ excerpts K#]
    RET --> CTX
    CTX --> GEN[Draft answer<br/>Haiku 5.5, cites F# / K#]
    GEN --> VER[Claim verifier]
    VER -->|all supported| OUT[Answer<br/>Pydantic contract]
    VER -->|core claim fails| RETRY[1 retry] --> VER
    RETRY -->|still fails| ABS2[Abstain:<br/>'not found' + what was searched]
```

1. **Route.** One Haiku call returns a plan, validated with Pydantic, that sorts the question as narrative, numeric, multi-period/multi-entity, advice or out of scope. Advice is refused, because the system gives no investment advice.
2. **Fetch facts.** `get_fact(entity, concept, period)` returns the XBRL value with its accession number, form and filed date, or `not_found`. Fiscal periods follow each filer's own calendar: Nike's fiscal year ends in May, and Best Buy's ends in late January.
3. **Compute.** `calculator(expression, inputs)` evaluates in Python and returns both the result and the formula it used. The LLM only reads the result.
4. **Retrieve.** Narrative questions, and the narrative part of mixed questions, go through the retrieval engine. Each excerpt gets a citation id.
5. **Draft.** Haiku 5.5 writes the answer and must cite `F#` (facts) or `K#` (excerpts).
6. **Verify.** The draft is split into atomic claims. Numeric and comparative claims are recomputed from facts, within the filing's stated rounding. Narrative claims get an entailment check against the cited excerpt. Every cited id must exist. A final sweep puts ⚠ on any number that wasn't verified.
7. **Contract.** The answer is a Pydantic object, and the contract rejects any unverified number that lacks ⚠ ([`verify/contract.py`](src/tieout/verify/contract.py)). If the core claim still fails after one retry, the pipeline abstains and says what it searched.

The ⚠ policy ([ADR 0027](docs/decisions/0027-verifier-warning-policy.md)): ⚠ goes on numbers and on cited claims that couldn't be verified. Uncited connective reasoning is labelled `reasoning` instead of being flagged.

---

## Ingestion

[`ingest/`](src/tieout/ingest/) turns raw filings into clean, structured, citable units. Raw files are immutable, and every cleaning step writes derived artifacts.

| Step | What it does | Module |
| --- | --- | --- |
| Fetch | Allowlisted hosts, per-host rate limit, `raw_hash`; skips a file whose hash hasn't changed; never overwrites raw files | `fetch.py` |
| Parse | Docling with page numbers and bounding boxes, OCR off ([ADR 0014](docs/decisions/0014-docling-parser.md)); parsed output cached by `raw_hash` | `parse.py` |
| Clean | Page furniture, HTML junk, unicode/ligatures/hyphens, number normalization with scale metadata, removal of TOC and index pages | `clean.py` |
| Dedupe | By `page_hash` within a document; re-uploads are caught by `raw_hash` | `pipeline.py` |
| Structure | Section paths from headings (Item 7 › Results of Operations › …) | `structure.py` |
| Tables | Kept whole as units; long tables split into row groups with the header repeated; caption, units/scale and period columns stored as metadata | `tables.py` |
| Scan | Rule-based prompt-injection scan; hits go to quarantine and never into the index ([ADR 0017](docs/decisions/0017-quarantine-jsonl.md)) | `scan.py` |

**Check passed:** all 84 FinanceBench documents (12,013 pages) ingest with pages intact. No gold evidence page is missing, a 20-table header spot check passed 20/20, and a second run changed nothing.

---

## Retrieval engine

Every stage is a switch in the pipeline config ([`pipelines/rag.py`](src/tieout/pipelines/rag.py)). Each one becomes one ablation row and stays only if it earns its cost.

| Stage | Approach | Status |
| --- | --- | --- |
| Chunking | Structure-aware (384 tokens), never crosses a section or table boundary; each chunk carries a context header (company, fiscal period, doc type, section path) | ✅ measured on dev (+0.17 page R@5) |
| Parent–child | 128-token children retrieved, parents of up to 1,500 tokens returned | ✅ measured on dev (no gain) |
| Embeddings / vector search | `text-embedding-3-small`, pgvector HNSW, cosine | ✅ in use |
| Metadata pre-filters | Entity and fiscal year pulled from the question by rules (no LLM), applied **in SQL before ranking** with pgvector iterative index scans | 🟡 code written; next ablation row |
| Lexical search | Postgres FTS (`tsvector`, `ts_rank_cd`), context header indexed too | 🟡 code written |
| Fusion | Reciprocal Rank Fusion of dense + FTS (k = 60, tuned on dev) | 🟡 code written |
| BM25 comparison | `bm25s` vs Postgres FTS, eval-only ([ADR 0011](docs/decisions/0011-fts-with-bm25-ablation.md)) | 🟡 code written |
| Query transforms | Rewrite, multi-query, HyDE, decomposition, routing; the LLM only writes search text | 🟡 code written |
| Two-stage | doc → page → chunk, diversifying pages to target page recall | 🟡 code written |
| Rerank | `bge-reranker` cross-encoder on local CPU, top 30 → 5–8 ([ADR 0019](docs/decisions/0019-reranker-and-bm25-deps.md)) | ⏳ not started |
| Context assembly | Dedupe, parent expansion, ordering, token budget, citation ids, delimiters that keep document text apart from instructions | 🟡 partly in use (citation ids, budget, ordering) |

---

## Facts and the claim verifier

**Facts** ([`facts/`](src/tieout/facts/)):
- 897,430 XBRL facts for 32/32 corpus companies, from SEC company facts. Requests are rate-limited and cached, and the User-Agent is descriptive, per SEC fair-access rules.
- Key: (entity, concept, period, unit). Provenance: accession number, form and filed date. Restated values from later filings are kept as separate rows, and the default policy returns the value as first reported.
- A hand-maintained **concept alias map** (31 concepts, 57 tags) covers companies that switch XBRL tags between years.
- **Period normalization** handles 3-month vs year-to-date durations, instant vs duration facts, and non-calendar fiscal years. A 16/16 spot check of known values passed.

**Verifier** ([`verify/`](src/tieout/verify/)): claim splitting and entailment both use Haiku 5.5, each as one batched call per answer ([ADR 0026](docs/decisions/0026-verifier-models.md)). Numeric recompute and the citation check are pure code. Dates, durations and formula constants are never treated as amounts. Corrections happen only when exactly one cited value of the same kind of quantity fits.

---

## Evaluation discipline

The eval harness was built **before** any RAG code.

- **Benchmark:** [FinanceBench](https://github.com/patronus-ai/financebench) open-source set, 150 questions over 84 filings. All 150 are usable, and evidence pages are 0-based.
- **Split:** stratified by question type into 75 dev and 75 test ([ADR 0013](docs/decisions/0013-financebench-split.md)). The test split is **locked**: its SHA-256 is recorded in [evals/LOCKED_TEST.md](evals/LOCKED_TEST.md), and a unit test fails if it changes.
- **Rules:** tune on dev only, report on test, and never inspect test failures while tuning.
- **Metrics:** page and document recall@k, precision@k, MRR, nDCG@k, numeric match with tolerance rules, LLM-judge correctness, faithfulness ([ADR 0025](docs/decisions/0025-faithfulness-metric.md)), abstention rate, $/query and p95 latency.
- **Logging:** every run records its config, git SHA, metrics and cost, both in the `eval_runs` table and in [`evals/runs.jsonl`](evals/runs.jsonl).
- **One technique = one config toggle = one ablation row = one commit.**

---

## Running it locally

Requirements: [uv](https://docs.astral.sh/uv/) (it installs the pinned Python 3.12), Docker, an Anthropic API key and an OpenAI API key (embeddings only).

```bash
cp .env.example .env              # fill in API keys; SEC_USER_AGENT needs your own contact string
uv sync                           # install dependencies
docker compose up -d db           # Postgres 17 + pgvector
uv run alembic upgrade head       # create tables

# Data
uv run python -m tieout.evals.financebench     # download FinanceBench (idempotent, SHA-256 manifest)
uv run python -m tieout.ingest.parse           # Docling parse (cached; about 0.7 s/page on 8 threads)
uv run python -m tieout.ingest.pipeline        # clean, structure, tables, scan → Postgres
uv run python -m tieout.facts.xbrl             # SEC XBRL company facts (rate-limited, cached)

# Evaluate a config
uv run python -m tieout.evals.run --config configs/naive.yaml --split dev --limit 5   # smoke test
uv run python -m tieout.evals.run --config configs/facts_verifier.yaml --split dev

# Quality checks
uv run pytest -q -p no:warnings   # 174 tests; DB tests skip if Postgres is down
uv run ruff format src tests && uv run ruff check src tests && uv run mypy
```

Each file in [`configs/`](configs/) is one ablation row: `naive`, `struct`, `parent_child`, `verified_base`, `facts_route`, `facts_verifier`, and so on. Eval runs call paid APIs. A full 75-question dev run costs roughly $0.05–$1, depending on whether the faithfulness judge is on.

---

## Repo layout

```
src/tieout/
  ingest/      fetch, Docling parse, clean, structure, tables, injection scan
  index/       naive + structure-aware chunking, embeddings
  retrieval/   pre-filters, dense, FTS, RRF, BM25 (eval-only), query transforms, two-stage, context
  facts/       XBRL loader, alias map, period normalization, get_fact, calculator
  verify/      claim splitter, numeric checker, entailment, output contract
  pipelines/   naive, rag (retrieval toggles), router, verified
  evals/       harness: metrics, judge, faithfulness, splits, runner, calibration
  llm/         provider interface + Anthropic implementation + pricing
evals/         split, LOCKED_TEST.md, METRICS.md, ABLATION.md, runs.jsonl, judge calibration
configs/       one YAML per ablation row
docs/          BRIEF.md (design), TASKS.md (progress), OPEN_QUESTIONS.md, decisions/ (ADRs)
data/raw/  data/derived/   gitignored
```

Planned: `changes/`, `agents/`, `api/`, `mcp/`, `web/` (React + TypeScript) and `infra/`.

---

## Roadmap

| Stage | Scope | Status |
| --- | --- | --- |
| 1 | Eval harness + naive baseline | ✅ done |
| 2 | Ingestion + retrieval engine | 🟡 ingestion done; retrieval ablation rows in progress |
| 3 | Facts + verifier | ✅ done (provisional on row-2 retrieval) |
| 4 | Change report + investigator agent + evidence UI | ⏳ (the MVP line) |
| 5 | Production layer: EDGAR polling, ACL, red team, cache, Langfuse, CI eval gate | ⏳ |
| 6 | Chat tab + chat agent + MCP server | ⏳ |
| 7 | Municipal stage (Ontario FIR) | ⏳ |
| 8 | Deploy (Render, then AWS) | ⏳ |

Stage order follows [ADR 0008](docs/decisions/0008-stage-order-report-before-production.md): the change report comes before the production layer.

---

## Where it still fails

An honest list, kept up to date as stages finish:

- **Page recall is about 0.4 at k=5.** The right page often isn't among the top 5 excerpts. Most of the remaining stage-2 work targets this.
- **Gross profit and some line items aren't in XBRL** for many filers (16/32 report a gross-profit line). Questions about them fall back to text retrieval, which is less accurate.
- **The verifier flags often.** Even with policy B, about 70% of dev answers carry at least one ⚠, mostly on cited narrative claims the entailment judge rates "unclear". It is safe, but noisy.
- **Latency.** The full verified pipeline has a p95 of about 23 s, against about 5 s for plain RAG.
- **Metadata gaps.** FinanceBench gives no filing dates for most documents, so they were backfilled from XBRL for 71/72 10-K/10-Qs. 8-Ks and earnings releases have none. One document (`ULTABEAUTY_2023_10K`) likely carries a fiscal-year label that is one year off.
- **Not yet measured:** change-detection precision/recall, ACL leak rate and prompt-injection resistance (stages 4–5).

---

## Design decisions

Accepted decisions are recorded as ADRs in [docs/decisions/](docs/decisions/). The key ones:

- [0001](docs/decisions/0001-one-postgres.md) One Postgres for vectors, lexical search, facts and results
- [0002](docs/decisions/0002-postgres-fts-not-bm25.md) / [0011](docs/decisions/0011-fts-with-bm25-ablation.md) Postgres FTS in production; BM25 only as an ablation row
- [0003](docs/decisions/0003-acl-prefilter-only.md) ACL is an SQL pre-filter, never a post-filter
- [0004](docs/decisions/0004-code-computes-numbers.md) Code computes numbers, the LLM never does
- [0005](docs/decisions/0005-bounded-agents.md) Agents are bounded: allowlisted read-only tools, step/token/time caps
- [0007](docs/decisions/0007-llm-provider-anthropic.md) Anthropic models behind one provider interface (Haiku 5.5 generates, Sonnet 5.5 judges)
- [0013](docs/decisions/0013-financebench-split.md) Stratified 75/75 split, test locked
- [0014](docs/decisions/0014-docling-parser.md) Docling parser
- [0025](docs/decisions/0025-faithfulness-metric.md) Faithfulness metric
- [0027](docs/decisions/0027-verifier-warning-policy.md) Verifier ⚠ policy

---

## Data and licences

- [FinanceBench](https://github.com/patronus-ai/financebench) (questions, answers and filing PDFs) is licensed **CC BY-NC 4.0**: non-commercial use, with attribution. TieOut uses it only as an evaluation benchmark.
- SEC EDGAR data (XBRL company facts) is public. Requests follow SEC fair-access rules: a descriptive User-Agent, rate limiting and cached downloads.
- Ontario FIR data (stage 7) is published under the Open Government Licence – Ontario.
- Any synthetic "internal" documents, used for the ACL demo and leak eval, will be labelled **SYNTHETIC**. Planted prompt-injection documents never enter the clean benchmark corpus.
- TieOut does not give investment advice. Its guardrail refuses such requests.
