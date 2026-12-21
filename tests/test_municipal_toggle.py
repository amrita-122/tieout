"""ADR 0068: the municipal toggle changes nothing for companies and opens FIR concepts
for municipalities."""

import hashlib
import json
from dataclasses import asdict

import pytest

from tieout.agents import chat
from tieout.facts.aliases import concepts_for
from tieout.pipelines import router
from tieout.pipelines.router import FactRequest, Plan, PlanError, validate


def _h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()[:16]


def test_sec_prompts_and_schemas_unchanged() -> None:
    # fingerprints of the FinanceBench-tuned prompts before ADR 0068 (commit 1af425c)
    assert _h(router.SYSTEM) == "272871869faeb1ac"
    assert _h(chat.system_prompt(["Town of Oakville", "3M"], 8)) == "7a1638c453d5fa61"
    specs = json.dumps([asdict(t) for t in chat.tool_specs()], sort_keys=True, default=str)
    assert _h(specs) == "e99ca429d4683ed1"


def _plan(concept: str) -> Plan:
    f = FactRequest(name="a", entity="City of Burlington", concept=concept, period="FY2023")
    return Plan(route="numeric", facts=[f])


def test_router_concepts_per_domain() -> None:
    muni = frozenset(concepts_for("municipality"))
    assert validate(_plan("AccumulatedSurplus"), muni).facts[0].concept == "AccumulatedSurplus"
    with pytest.raises(PlanError):
        validate(_plan("AccumulatedSurplus"))  # not a company concept
    with pytest.raises(PlanError):
        validate(_plan("NetIncome"), muni)  # no FIR tag
    assert "AccumulatedSurplus" in router.MUNICIPAL_SYSTEM
    assert "Ontario" in router.MUNICIPAL_SYSTEM and "NetIncome" not in router.MUNICIPAL_SYSTEM


def test_agent_municipal_variant() -> None:
    p = chat.system_prompt(["City of Burlington"], 8, municipal=True)
    assert "Ontario municipalities" in p and "company financial filings" not in p
    spec = {t.name: t for t in chat.tool_specs(municipal=True)}["get_fact"]
    text = json.dumps(asdict(spec), default=str)
    assert "Financial Information Return" in text and "AccumulatedSurplus" in text
    assert '"NetIncome"' not in text


def test_fir_facts_are_labelled_fir() -> None:
    """ADR 0070: FIR facts are shown as FIR (models and the faithfulness judge); SEC
    facts keep their XBRL label."""
    from decimal import Decimal

    from tieout.evals.faithfulness import _fact_line
    from tieout.verify.contract import FactRef

    kw = {"id": "F1", "entity": "X", "concept": "Revenue", "period": "FY2023"}
    fir = FactRef(
        **kw, value=Decimal(1), unit="CAD", tag="slc.10X", accession_no="FIR2023-1", form="FIR"
    )
    sec = FactRef(
        **kw, value=Decimal(1), unit="USD", tag="us-gaap:Revenues", accession_no="0001", form="10-K"
    )
    assert (fir.source, sec.source) == ("FIR", "XBRL")
    line = _fact_line(fir.model_dump(mode="json"))
    assert line.startswith("[F1] X Revenue FY2023: 1 CAD (source: FIR slc.10X, FIR2023-1")
