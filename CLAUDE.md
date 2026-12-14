# CLAUDE.md — TieOut

It is a **verified filing change monitor**. When a company (SEC 10-K/10-Q) or an Ontario municipality publishes a new filing, it:
- reports what changed since the previous comparable filing,
- proves every number against official structured data (XBRL / FIR),
- shows the evidence page by page.

 Its value is **measured proof**: ablations, verification, change-detection precision/recall, and leak/injection metrics.

## Read these first

| File | What it holds |
| --- | --- |
| [docs/BRIEF.md](docs/BRIEF.md) | Full design (source of truth; frozen; changed only via ADR) |
| [docs/TASKS.md](docs/TASKS.md) | Stages, tasks, done-when checks, current status, session log |
| [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md) | Decisions waiting on the user |
| [docs/decisions/](docs/decisions/) | ADRs (accepted decisions; they override BRIEF.md where they conflict) |

Jump-to sections in BRIEF.md:
- [Architecture](docs/BRIEF.md#architecture)
- [Ingestion](docs/BRIEF.md#ingestion-pipeline)
- [Retrieval](docs/BRIEF.md#indexing-and-retrieval-engine)
- [Verifier](docs/BRIEF.md#verification-layer-and-facts)
- [Change detection](docs/BRIEF.md#change-detection-engine)
- [Agents](docs/BRIEF.md#agents)
- [Security](docs/BRIEF.md#security-guardrails-and-access-control)
- [Freshness](docs/BRIEF.md#freshness-versioning-and-deletion)
- [Evaluation](docs/BRIEF.md#evaluation-plan)
- [Data model](docs/BRIEF.md#data-model)
- [API/MCP](docs/BRIEF.md#api-and-mcp-surface)

At the start of every session, read `docs/TASKS.md`. Check where things stand, and check `OPEN_QUESTIONS.md` for anything answered since.

## Decision gate (non-negotiable)

The user approves every important decision. **Stop and ask before:**
- adding, removing or swapping a dependency, library, service or external API;
- choosing or changing an LLM, embedding model, reranker or provider;
- any schema change beyond the data model in BRIEF.md (including new columns);
- changing scope, stage order, a "done when" criterion, an eval metric, an eval set or the dev/test split;
- anything touching ACL, security, guardrails or the red-team method;
- spending real money beyond small dev runs (state the estimated $ first), or any paid cloud resource;
- deviating from BRIEF.md or an ADR in any way, even when it looks like an improvement;
- anything outward-facing (pushing to a remote, deploying, emailing or Slack digests, contacting SEC with a User-Agent).

How to ask:
1. Add the question to `docs/OPEN_QUESTIONS.md` with options and a recommendation.
2. Ask the user. Do not proceed on that point while waiting; work on something unblocked or stop.
3. Once answered, write an ADR (`docs/decisions/NNNN-slug.md` from `0000-template.md`) and move the question to "Resolved".

Small implementation choices inside an approved design need no gate: function names, file layout within the target layout, test structure. Mention them in the session log.

## Invariants (from the brief; never break)

- **The LLM never does arithmetic.** Code computes, and the verifier checks every number. Never show an unverified number without ⚠.
- **ACL is an SQL pre-filter, never a post-filter.** The ACL scope comes from the server/session role, never from the model. Cache keys include acl_scope.
- **Eval discipline.** The eval harness comes before RAG code.
  - Tune on dev only. Report on the locked test split. Never inspect test failures while tuning.
  - Every eval run is logged (config, git SHA, metrics, cost).
- **One technique = one config toggle = one ablation row = one commit.** A feature is in scope only if it adds an eval row or a visible demo part.
- **Data hygiene:**
  - Raw files are immutable; cleaning writes derived artifacts.
  - Record source_url and retrieval date for every document.
  - Synthetic docs are labelled SYNTHETIC.
  - Injection docs never enter the clean benchmark corpus.
- **Agents are bounded:** read-only allowlisted tools, validated arguments, step/token/time caps. Each is measured against a plain pipeline.
- **SEC fair access:**
  - Send a descriptive User-Agent (contact string supplied by the user; never invent one or use personal details without asking).
  - Rate-limit requests and cache raw downloads.
- **Secrets:** only in `.env` / a secrets manager. Never in prompts, logs or commits.
- **No investment advice.** The guardrail refuses it.

## Workflow

1. Pick the next unchecked task in the **current stage** of `docs/TASKS.md`. Do one task at a time.
2. Before writing a module, re-read the matching BRIEF.md section and any ADRs.
3. Write tests alongside the code. A task is done only when its check passes.
4. Tick the task. Add a one-line entry to the Session log: date, what was done, metric or result if any.
5. Commit per task with a clear message. Use a branch per stage (`stage-1-eval-harness`, …). Never push without asking.
6. Report honestly: failing tests, skipped steps and metric drops are stated plainly.

## Stack

Stack per BRIEF.md and ADRs:
- **Runtime:** Python 3.12 (pinned via uv; the system Python is 3.15), managed with **uv**.
- **Backend:** FastAPI + Pydantic, LangGraph.
- **Database:** Postgres + pgvector, with Postgres FTS (lexical search) and Alembic (migrations).
- **Parsing:** Docling (PyMuPDF for the baseline).
- **Models:** OpenAI text-embedding-3-small for embeddings; bge-reranker on local CPU.
- **LLMs:** Anthropic Haiku 5.5 for generation and Sonnet 5.5 as judge, behind one provider interface (ADR 0007).
- **Tooling:** Langfuse, React + TypeScript (`web/`), the official MCP Python SDK, Docker Compose, GitHub Actions.

Local machine notes: Docker is installed. Node v26 (LTS, Homebrew) is installed for stage 4. psql is not installed: use `docker compose exec -T db psql -U tieout -d tieout`.

### Commands
```
uv sync                                   # install deps
docker compose up -d db                   # Postgres 17 + pgvector 0.8.7
uv run alembic upgrade head               # migrations
uv run pytest -q -p no:warnings           # tests (DB tests skip if Postgres is down)
uv run ruff format src tests && uv run ruff check src tests && uv run mypy
uv run python -m tieout.evals.financebench   # download FinanceBench (idempotent)
uv run python -m tieout.evals.usable         # usability check
uv run python -m tieout.evals.run --config configs/naive.yaml --split dev [--limit 5]
```
Anthropic auth comes from `ant auth login` or ANTHROPIC_API_KEY. OpenAI and SEC values are in `.env`.

## Repo layout (target)

```
src/tieout/
  ingest/      # fetch, parse, clean, dedupe, structure, tables, injection scan
  index/       # chunking, embeddings, index versions
  retrieval/   # filters, dense, FTS, RRF, query transforms, rerank, context assembly
  facts/       # XBRL / FIR loaders, alias map, get_fact, calculator
  verify/      # claim splitter, numeric checker, entailment judge, abstention
  changes/     # numeric diffs, restatements, risk-factor matching
  agents/      # investigator + chat LangGraph graphs
  pipelines/   # end-to-end answer pipelines (one per ablation config family)
  evals/       # eval harness code (data, splits and docs live in top-level evals/)
  llm/         # provider interface (Anthropic impl)
  api/         # FastAPI app
  mcp/         # MCP server
evals/         # eval data: splits, LOCKED_TEST.md, METRICS.md, runs.jsonl
configs/       # pipeline configs (one per ablation row)
web/           # React frontend
infra/         # IaC (stage 8)
data/raw/  data/derived/   # gitignored
docs/
```
