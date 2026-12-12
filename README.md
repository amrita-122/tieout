# TieOut

A verified filing change monitor. When a company or municipality publishes a new financial filing, TieOut reports what changed, proves every number against official structured data (SEC XBRL, Ontario FIR), and shows the evidence page by page.

Work in progress. See [docs/BRIEF.md](docs/BRIEF.md) for the design and [docs/TASKS.md](docs/TASKS.md) for progress. Results tables will appear here as stages complete.

## Data and licences

- [FinanceBench](https://github.com/patronus-ai/financebench) (questions, answers and filing PDFs) is licensed CC BY-NC 4.0: non-commercial use, with attribution. TieOut uses it only as an evaluation benchmark.
- SEC EDGAR data (XBRL company facts) is public; requests follow SEC fair-access rules (descriptive User-Agent, rate-limited, cached).
