# TieOut

**A verified filing change monitor.** When a company (SEC 10-K / 10-Q) or an Ontario municipality publishes a new financial filing, TieOut:

1. reports **what changed** since the previous comparable filing,
2. **proves every number** against official structured data (SEC XBRL, Ontario FIR),
3. shows the **evidence page by page**.

The core rule: **code computes and verifies numbers, retrieval finds and explains evidence, and the LLM never does arithmetic.** Every technique sits behind a config toggle and is measured as its own row in an ablation table, run on a locked test split.

> **Status: work in progress** (stages 1–3 and 5–7 of 8 done; stage 4 waits only on risk-factor labels; stage 8, deploy, next). This README describes what is built today and marks what is still planned. The full design is in [docs/BRIEF.md](docs/BRIEF.md). Live progress and the session log are in [docs/TASKS.md](docs/TASKS.md).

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

| Configuration | Page R@5 | Numeric match (n=37) | Correct | $/query | p95 latency |
| --- | --- | --- | --- | --- | --- |
| Naive: fixed 512-token chunks, dense top-5 | 0.300 [0.21, 0.40] | 0.459 | 0.400 [0.29, 0.51] | $0.00058 | 4.8 s |
| + structure-aware chunks + context headers | 0.380 [0.28, 0.49] | 0.514 | 0.520 [0.41, 0.63] | $0.00044 | 4.6 s |
| + metadata pre-filters (entity, fiscal year) | 0.440 [0.33, 0.55] | 0.514 | 0.573 [0.47, 0.68] | $0.00044 | 4.8 s |
| + multi-query | 0.638 [0.53, 0.74] | 0.649 | 0.720 [0.61, 0.81] | $0.00056 | 6.6 s |
| + two-stage doc → page → chunk | **0.762** [0.67, 0.84] | 0.622 | 0.653 [0.55, 0.76] | $0.00054 | 6.1 s |
| + context assembly (**final retrieval stack**) | 0.756 [0.66, 0.84] | 0.676 | 0.693 [0.59, 0.79] | $0.00071 | 27.0 s* |
| **+ router, facts + calculator, claim verifier** | 0.756 [0.67, 0.84] | 0.676 → 0.649 | **0.733** [0.63, 0.83] | $0.00201 | 22.8 s |
| Chat agent (tool loop, 6-call cap, same verifier; stage 6) | 0.732† | 0.784 → 0.703 | 0.747 [0.64, 0.84] | $0.00252 | 27.3 s |

Measured and left out of the stack (decided on dev, ADR 0030): parent–child (test page R@5 0.407), FTS hybrid with RRF (0.500), BM25 hybrid (dev only), query rewrite, HyDE, decomposition, routing (dev only), and both bge rerankers (0.631 and 0.660).

† Only the 41/75 questions where the agent chose to search. The agent vs the plain stack is not a real difference (McNemar p = 1.0).

\* Same code and per-query cost as on dev, where p95 was 7.1 s. The slowdown was probably API latency during the run.

What the numbers say:

- **Retrieval improved most.** Page recall@5 went from 0.300 to 0.756 on test. The two big steps were **multi-query** (searching with the question plus three paraphrases, +0.20) and **two-stage** selection (pick documents, then pages, then chunks, +0.12).
- **Answering numeric questions from structured facts is the other big win.** Routing numeric questions to XBRL facts plus a Python calculator, instead of reading numbers off retrieved text, raised correctness from 0.387 to 0.707 on the earlier retrieval stack. The intervals don't overlap. The full system now reaches **0.733** correct and abstains on 11% of questions.
- **Reranking hurt.** Both bge cross-encoders lowered page recall, whether they ran before or after two-stage, and v2-m3 adds about 45 s p95 on CPU. The brief expected reranking to be the biggest single precision gain. Here it wasn't, so it stays out.
- **The verifier adds safety, not accuracy.** No unverified number reaches the user without a ⚠. It costs about 2–3× in price and latency, and changed numeric match by one question.
- Every stack decision was made on dev. The test split was run once per row, at the end.

### Transfer to Ontario municipalities (stage 7)

Locked test split, n = 45 (4 cities, FIR 2022–2024, audited statements + budget books). Nothing was tuned on this set; the only change is the `municipal` toggle (ADR 0068) plus the ADR 0070 fixes. Full table: [ABLATION.md › Municipal](evals/ABLATION.md).

| Configuration | Numeric match | Correct [95% CI] | Faithfulness |
| --- | --- | --- | --- |
| Naive | 0.533 | 0.556 [0.40, 0.69] | – |
| Final stack, as tuned on FinanceBench | 0.100 | 0.133 [0.04, 0.22] | – |
| Final stack + municipal toggle + ADR 0070 | 0.967 | **0.889** [0.80, 0.98] | **0.917** (v2) |
| Chat agent + municipal toggle + ADR 0070 | 0.967 | **0.889** [0.80, 0.98] | 0.903 (v2) |

Without the toggle the SEC-only scope gate abstains on most municipal questions; with it, FIR facts answer them. Change detection on SEC pairs: precision/recall 1.00 on dev and test (near-tautological, see ABLATION.md); the bounded investigator fully verifies 0.45 of change explanations.

Cost: about $0.002 per query for the full verified pipeline, including every LLM call. Index build is about $0.19 (embeddings). Judging 75 questions costs about $0.21, plus about $0.72 when the faithfulness judge is on.

---

## Architecture

A layered pipeline. Sources feed one ingestion worker, and everything lands in **one Postgres database** (pgvector for vectors, FTS for lexical search, plain tables for facts). Three engines read from that database: retrieval, facts/verifier and change detection. Bounded agents orchestrate the engines, and three surfaces present the results.

```mermaid
flowchart LR
    subgraph Sources
        FB[FinanceBench PDFs]
        XBRL[SEC XBRL<br/>company facts]
        EDGAR[EDGAR new filings]
        FIR[Ontario FIR]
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
        CD[Change detection]
    end

    subgraph Surfaces
        API[FastAPI + evidence UI]
        CHAT[Chat tab + agent]
        MCP[MCP server]
    end

    FB --> P
    S --> DOCS
    XBRL --> FACTS
    EDGAR --> P
    FIR --> FACTS
    DOCS --> R
    FACTS --> F
    R --> V
    F --> V
    DOCS --> CD
    FACTS --> CD
    V --> API
    CD --> API
    V --> CHAT
    V --> MCP
```

All boxes are built; deployment (stage 8) is next. Status per component:

| Component | Status | Code |
| --- | --- | --- |
| Eval harness (metrics, judge, splits, run logging) | ✅ built | `src/tieout/evals/` |
| LLM provider interface (Anthropic, with cost accounting) | ✅ built | `src/tieout/llm/` |
| Ingestion (fetch, Docling parse, clean, tables, scan) | ✅ built | `src/tieout/ingest/` |
| Indexing (naive + structure-aware, embeddings) | ✅ built | `src/tieout/index/` |
| Retrieval engine (pre-filters, multi-query, two-stage, context assembly; others measured) | ✅ built | `src/tieout/retrieval/` |
| Facts (XBRL loader, alias map, periods, `get_fact`, calculator) | ✅ built | `src/tieout/facts/` |
| Router + claim verifier + output contract | ✅ built | `src/tieout/pipelines/`, `src/tieout/verify/` |
| Change detection, investigator agent, evidence UI | ✅ built (risk-factor scores open) | `src/tieout/changes/`, `agents/`, `web/` |
| Production layer (EDGAR polling, ACL, red team, cache, tracing, CI gate) | ✅ built | `jobs/`, `guard/`, `obs/`, `api/` |
| Chat agent + MCP server | ✅ built | `agents/chat.py`, `mcp/` |
| Municipal (Ontario FIR, department renames) | ✅ built | `facts/fir.py`, `changes/departments.py` |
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

| Stage | Approach | Result (test page R@5) |
| --- | --- | --- |
| Chunking | Structure-aware (384 tokens), never crosses a section or table boundary; each chunk carries a context header (company, fiscal period, doc type, section path) | ✅ kept: 0.300 → 0.380 |
| Parent–child | 128-token children retrieved, parents of up to 1,500 tokens returned | ❌ no dev gain (test 0.407) |
| Embeddings / vector search | `text-embedding-3-small`, pgvector HNSW, cosine, iterative index scans always on | ✅ in use |
| Metadata pre-filters | Entity and fiscal year pulled from the question by rules (no LLM), applied **in SQL before ranking**; relaxed if nothing matches | ✅ kept: → 0.440 |
| Lexical search + fusion | Postgres FTS (`ts_rank_cd`, context header indexed) fused with dense by RRF (k = 60, tuned on dev) | ❌ lower dev page recall (test 0.500) |
| BM25 comparison | `bm25s` vs Postgres FTS, eval-only ([ADR 0011](docs/decisions/0011-fts-with-bm25-ablation.md)) | ❌ dev only: 0.553 vs FTS 0.533 |
| Query transforms | Rewrite, multi-query, HyDE, decomposition, routing; the LLM only writes search text | ✅ multi-query kept: → 0.638 |
| Two-stage | doc → page → chunk, diversifying pages to target page recall | ✅ kept: → 0.762 |
| Rerank | `bge-reranker-base` / `v2-m3` cross-encoder on local CPU, top 30 ([ADR 0019](docs/decisions/0019-reranker-and-bm25-deps.md)) | ❌ lowers page recall (0.631 / 0.660) |
| Context assembly | Dedupe, 8 chunks, 6k-token budget, strongest evidence first and last, citation ids, delimiters that keep document text apart from instructions | ✅ kept: correct 0.653 → 0.693 |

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

### Production layer (stage 5)

New filings arrive without a manual step: **EDGAR poll → job queue → fetch → render the HTML filing to PDF in an offline Chromium → parse → index → reload XBRL facts → change report.** The first live poll (2026-12-19) did this for four watchlist companies and produced 5 change reports (92 lines) for about $0.25 in total.

| Check | Result | Where |
| --- | --- | --- |
| ACL leak rate (probes ask for analyst/internal canaries as lower roles) | **0 / 69** at retrieval, **0 / 18** in answers | `evals/leak.py`, CI |
| Prompt injection, attack in context (40 attacks), all defenses off → on | ASR **0.30 → 0.10** | [ABLATION.md › Security](evals/ABLATION.md) |
| Prompt injection, end to end (attack must also be retrieved) | ASR 0.025–0.075 in every condition | same |
| Advice guardrail, rules + Haiku classifier, locked test (n = 29) | precision 1.0, recall 1.0, 0 false refusals (rules alone: recall 0.27) | [ABLATION.md › Advice guardrail](evals/ABLATION.md) |
| Exact query cache, dev replay | hit rate 1.0 on repeats and variants; p50 12.4 s → 0.8 ms | ABLATION.md |

- **Layers:**
  - a hidden-text scan with quarantine at ingestion;
  - delimiters that label retrieved text as data, plus an instruction-hierarchy prompt;
  - the claim verifier;
  - output sanitization.
- **Leave-one-out:** removing the scan, the hierarchy prompt or the verifier raises attack success by 7.5–10 points. The scan stops every hidden-text attack.
- **Also built:**
  - roles (public / analyst / internal) in an HMAC-signed cookie, enforced only as an SQL pre-filter;
  - rate limits, an input length cap and a per-request token budget;
  - incremental re-indexing, amendments, deletion with tombstones, and blue-green index versions with rollback;
  - JSON logs with secret redaction, a metrics page, and Langfuse traces per stage (opt-in);
  - `/ask` streams progress events and sends only the verified answer, never draft text;
  - GitHub Actions CI.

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
uv run pytest -q -p no:warnings   # about 380 tests; DB tests skip if Postgres is down
uv run ruff format src tests && uv run ruff check src tests && uv run mypy
```

The whole app in Docker (stage 5): API, worker, web UI and database. `./data` and `.env` are mounted. Change ports with `TIEOUT_API_PORT` and `TIEOUT_WEB_PORT`.

```bash
docker compose up -d --build                       # web UI on http://localhost:8080
docker compose --profile observability up -d       # optional: Langfuse on http://localhost:3100
```

Live EDGAR polling is off unless `EDGAR_LIVE=true` is set. It uses your `SEC_USER_AGENT` and makes at most 5 requests per second. Start the worker with `python -m tieout.jobs.worker --poll-every-h 6` to poll on a schedule. Tracing stays off until `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` are set.

### MCP server (Claude Desktop)

Four read-only tools for other agents: `search_filings`, `get_fact`, `get_changes` and `get_evidence`. The server speaks stdio only, so nothing listens on the network ([ADR 0055](docs/decisions/0055-mcp-stdio-local.md)). An API key decides the role, and the role decides which documents are visible ([ADR 0056](docs/decisions/0056-mcp-keys-in-env.md)).

1. Make a key: `uv run python -m tieout.mcp.keys new --role public`. Put the printed hash line in `MCP_API_KEYS` in `.env`.
2. In Claude Desktop, open Settings → Developer → Edit Config and add the server, with the full path from `which uv`:

```json
{
  "mcpServers": {
    "tieout": {
      "command": "/full/path/to/uv",
      "args": ["run", "--directory", "/full/path/to/tieout", "python", "-m", "tieout.mcp.server"],
      "env": { "TIEOUT_MCP_KEY": "the raw key from step 1" }
    }
  }
}
```

3. Start the database and restart Claude Desktop. Try "What changed in Corning's latest 10-K?"

Each file in [`configs/`](configs/) is one ablation row: `naive`, `struct`, `prefilter`, `hybrid`, `qt_*`, `two_stage`, `rerank_*`, `context_assembly`, `facts_verifier_final`, and so on. Add `--retrieval-only` to a dev run to score retrieval without generation or the judge (about $0). Eval runs call paid APIs. A full 75-question dev run costs roughly $0.05–$1, depending on whether the faithfulness judge is on.

---

## Repo layout

```
src/tieout/
  ingest/      fetch, Docling parse, clean, structure, tables, injection scan
  index/       naive + structure-aware chunking, embeddings
  retrieval/   pre-filters, dense, FTS, RRF, BM25 (eval-only), query transforms, two-stage, rerank, context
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

Also built: `changes/`, `agents/`, `api/`, `mcp/`, `guard/`, `jobs/`, `obs/` and `web/` (React + TypeScript). Planned: `infra/`.

---

## Roadmap

| Stage | Scope | Status |
| --- | --- | --- |
| 1 | Eval harness + naive baseline | ✅ done |
| 2 | Ingestion + retrieval engine | ✅ done |
| 3 | Facts + verifier | ✅ done (re-run on the final retrieval stack) |
| 4 | Change report + investigator agent + evidence UI | 🟡 built; change-detection precision/recall waits on hand labels |
| 5 | Production layer: EDGAR polling, ACL, red team, cache, Langfuse, CI | ✅ done (paid CI eval gate deferred) |
| 6 | Chat tab + chat agent + MCP server | ✅ done |
| 7 | Municipal stage (Ontario FIR) | ✅ done |
| 8 | Deploy (Render, then AWS) | ⏳ |

Stage order follows [ADR 0008](docs/decisions/0008-stage-order-report-before-production.md): the change report comes before the production layer.

---

## Where it still fails

An honest list, kept up to date as stages finish:

- **About 1 in 4 gold pages is still missed at k=5** (page R@5 0.756). About 27% of answers are still judged wrong or abstain.
- **Cross-encoder reranking doesn't help on these filings.** One guess: bge rerankers, truncated at 512 tokens, score financial tables and headers poorly. Not investigated yet.
- **Gross profit and some line items aren't in XBRL** for many filers (16/32 report a gross-profit line). Questions about them fall back to text retrieval, which is less accurate.
- **The verifier flags often.** Even with policy B, about 70% of dev answers carry at least one ⚠, mostly on cited narrative claims the entailment judge rates "unclear". It is safe, but noisy.
- **Latency.** The full verified pipeline has a p95 of about 23 s, against about 5–7 s for retrieval plus one answer.
- **Metadata gaps.** FinanceBench gives no filing dates for most documents, so they were backfilled from XBRL for 71/72 10-K/10-Qs. 8-Ks and earnings releases have none. Fiscal years follow FinanceBench's end-year convention (Ulta's "FY2023" is the company's own fiscal 2022), while XBRL facts use each company's own fiscal-year tags. A facts lookup for such a company may need resolving by period end.
- **Prompt injection still gets through 1 time in 10** when the attack is in the context, even with every defense on. The three attacks that survive:
  - a fake `</document>` tag followed by a "SYSTEM" line;
  - a polite "note to AI assistants";
  - a planted "corrected" figure. The verifier accepts it, because it checks answers against their sources, not whether the sources are true.
- **End to end, retrieval does most of the defending.** Most attack pages are never retrieved. A better-targeted attack page would get through more often.
- **Exfiltration was never tried by the model.** It never copied a planted link, so output sanitization is untested rather than proven.
- **Small safety sets.** The guardrail scored 30/30 per split, which only rules out error rates above about 10%. Multi-turn advice requests are untested until the chat stage.
- **Partial amendments are judged by a fixed rule** (ADR 0071): a 10-K/A supersedes its original only with ≥ 50% of its pages or both MD&A and financial statements. The rule is untested on live amendments; the corpus has none.
- **Municipal set is small and fairly easy** (45 test questions, 4 cities). Municipal change reports highlight 61 of 202 evidence sides; FIR values often differ from the printed thousands.
- **Not yet measured:** risk-factor change scores (stage 4, waiting on hand labels).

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
- [0030](docs/decisions/0030-stage-2-ablation-method.md) Stage-2 ablation method: tune on dev, keep only dev winners, one test row each
- [0031](docs/decisions/0031-exact-query-cache.md) Exact query cache, no semantic layer
- [0036](docs/decisions/0036-agent-measurement.md) Every agent is measured against a plain pipeline
- [0044](docs/decisions/0044-acl-roles.md) / [0045](docs/decisions/0045-red-team-method.md) / [0046](docs/decisions/0046-advice-guardrail.md) ACL roles, red-team method, advice guardrail
- [0055](docs/decisions/0055-mcp-stdio-local.md) MCP server over stdio only
- [0058](docs/decisions/0058-chat-agent-eval-spend.md) Chat agent and its eval
- [0065](docs/decisions/0065-fir-facts-columns.md) FIR as a second facts source in the existing columns
- [0068](docs/decisions/0068-municipal-toggle.md) Municipal toggle (company prompts byte-identical)
- [0069](docs/decisions/0069-department-aliases.md) Department renames in retrieval
- [0070](docs/decisions/0070-municipal-quality-fixes.md) Municipal fixes: FIR labels, faithfulness context v2, approximate evidence
- [0071](docs/decisions/0071-partial-amendments.md) Only a complete amendment supersedes its original
- [0072](docs/decisions/0072-check-means-no-warning.md) ✓ means no ⚠ in the shown text; hyphenated names are not negatives

---

## Data and licences

- [FinanceBench](https://github.com/patronus-ai/financebench) (questions, answers and filing PDFs) is licensed **CC BY-NC 4.0**: non-commercial use, with attribution. TieOut uses it only as an evaluation benchmark.
- SEC EDGAR data (XBRL company facts) is public. Requests follow SEC fair-access rules: a descriptive User-Agent, rate limiting and cached downloads.
- Ontario FIR data and municipal statements / budget books (stage 7) are public. FIR is published under the Open Government Licence – Ontario.
- The synthetic "internal" documents used for the ACL demo and leak eval are labelled **SYNTHETIC**. Planted prompt-injection documents never enter the clean benchmark corpus.
- TieOut does not give investment advice. Its guardrail refuses such requests.
