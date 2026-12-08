"""LLM-judge for answer correctness (Sonnet 5.5, ADR 0007).

Calibrated against 30 hand labels in stage 3; until then its agreement rate is
unknown, and numeric match (code-based) is the primary number metric.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from tieout.llm.base import LLMProvider, Usage

JUDGE_SYSTEM = """You grade answers to questions about company financial filings.

Compare the CANDIDATE answer with the GOLD answer (and its justification).
- correct: the candidate's final answer agrees with the gold answer. Numbers may differ only by rounding or by a stated unit (e.g. $1.58 billion vs $1577 million). Extra correct detail is fine.
- incorrect: the candidate gives a different answer, a wrong number, or a conclusion the gold contradicts.
- abstained: the candidate says it could not find or cannot answer, without committing to an answer.

Judge only agreement with the gold answer, not writing quality. Be strict about numbers."""


class Verdict(BaseModel):
    reason: str
    verdict: Literal["correct", "incorrect", "abstained"]


def judge(
    llm: LLMProvider,
    model: str,
    question: str,
    gold: str,
    justification: str | None,
    candidate: str,
    effort: str | None = None,
) -> tuple[Verdict | None, Usage]:
    user = (
        f"QUESTION:\n{question}\n\nGOLD ANSWER:\n{gold}\n\n"
        f"GOLD JUSTIFICATION:\n{justification or '(none)'}\n\nCANDIDATE ANSWER:\n{candidate}"
    )
    verdict, resp = llm.parse(
        model=model, system=JUDGE_SYSTEM, user=user, schema=Verdict, max_tokens=8000, effort=effort
    )
    return verdict, resp.usage
