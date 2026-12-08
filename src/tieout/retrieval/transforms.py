"""Query transformation (BRIEF.md › Indexing and retrieval engine).

One small-model call (Haiku 5.5, ADR 0007) turns the question into retrieval inputs:
- rewrite:     one focused search query (drops answer-format instructions)
- multi_query: the question plus 3 paraphrases, fused with RRF
- hyde:        a hypothetical filing excerpt is embedded for dense search; FTS keeps
               the question
- decompose:   sub-questions (one per metric/period/entity), fused with RRF
- route:       numeric vs narrative; numeric questions add a table-only search
The LLM only produces search text; it never sees documents here and never does
arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from tieout.llm.base import CostMeter, LLMProvider

KINDS = ("none", "rewrite", "multi_query", "hyde", "decompose", "route")

_BASE = (
    "You prepare search inputs for retrieving passages from SEC filings (10-K, 10-Q, 8-K, "
    "earnings releases). Keep company names, fiscal years, quarters and financial terms "
    "exactly. Drop instructions about answer format, rounding or persona. "
    "Output only what the schema asks for."
)
_PROMPTS = {
    "rewrite": "Rewrite the question as one concise search query naming the company, the "
    "period and the financial statement or section where the answer would appear.",
    "multi_query": "Write 3 different search queries for this question: use different "
    "wording, synonyms and the statement or section names where the answer would appear.",
    "hyde": "Write a short passage (60-120 words) as it might appear in the filing and that "
    "would answer the question. Use realistic line-item names. Use the placeholder X for "
    "every number; do not invent figures.",
    "decompose": "Split the question into the minimal set of self-contained sub-questions "
    "needed to retrieve the evidence (one per metric, period or entity). If it is already "
    "simple, return it unchanged as the only item. At most 4.",
    "route": "Classify the question. numeric: the answer needs figures from financial "
    "statements or tables (amounts, ratios, growth). narrative: the answer is descriptive "
    "text (risks, strategy, products, legal matters, segments described in prose).",
}


class _Rewrite(BaseModel):
    query: str


class _Queries(BaseModel):
    queries: list[str] = Field(max_length=4)


class _Hyde(BaseModel):
    passage: str


class _Route(BaseModel):
    route: Literal["numeric", "narrative"]


_SCHEMAS: dict[str, type[BaseModel]] = {
    "rewrite": _Rewrite,
    "multi_query": _Queries,
    "hyde": _Hyde,
    "decompose": _Queries,
    "route": _Route,
}


@dataclass
class Transformed:
    dense_texts: list[str]  # texts to embed; each gives a dense candidate list
    lexical_texts: list[str]  # texts for FTS (hybrid mode)
    table_search: bool = False  # add a table-only candidate list (route: numeric)
    detail: dict[str, object] = field(default_factory=dict)


def transform(
    question: str, kind: str, llm: LLMProvider, model: str, meter: CostMeter
) -> Transformed:
    if kind == "none":
        return Transformed([question], [question])
    if kind not in _PROMPTS:
        raise ValueError(f"unknown query transform {kind!r}")
    schema = _SCHEMAS[kind]
    out, resp = llm.parse(
        model=model,
        system=f"{_BASE}\n\n{_PROMPTS[kind]}",
        user=f"Question: {question}",
        schema=schema,
        max_tokens=1024,
    )
    meter.add("query_transform", resp.usage)
    if out is None:  # parse failure: fall back to the plain question, and record it
        return Transformed([question], [question], detail={"fallback": True})
    if isinstance(out, _Rewrite):
        return Transformed([out.query], [out.query], detail={"query": out.query})
    if isinstance(out, _Hyde):
        return Transformed([out.passage], [question], detail={"passage": out.passage})
    if isinstance(out, _Route):
        return Transformed(
            [question], [question], table_search=out.route == "numeric", detail={"route": out.route}
        )
    assert isinstance(out, _Queries)
    qs = [q for q in out.queries if q.strip()][:4]
    if kind == "multi_query":
        qs = [question, *qs]
    qs = qs or [question]
    return Transformed(qs, qs, detail={"queries": qs})
