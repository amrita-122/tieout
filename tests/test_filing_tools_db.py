"""FilingTools argument validation and ACL on the database (rolled back)."""

from collections.abc import Iterator
from contextlib import nullcontext
from typing import Any, cast

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.agents.tools import FilingTools, ToolArgError
from tieout.db import DocumentRow, EntityRow, get_engine
from tieout.llm.base import CostMeter, Usage
from tieout.retrieval.dense import Filters

pytestmark = pytest.mark.db


class FakePipe:
    """Just what FilingTools uses; records the filters retrieval would get."""

    def __init__(self, s: Session, scopes: tuple[str, ...]) -> None:
        self.s, self.acl_scopes = s, scopes
        self.rc: dict[str, Any] = {}
        self.filters: list[Filters | None] = []
        self.embedder = self

    def session(self) -> Any:
        return nullcontext(self.s)

    def embed(self, texts: list[str]) -> Any:
        return [[0.0]] * len(texts), Usage("e")

    def retrieve(self, q: str, tr: Any, vecs: Any, filters: Filters | None = None) -> Any:
        self.filters.append(filters)
        return [], {}


@pytest.fixture
def s() -> Iterator[Session]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        for name, scope, period in (
            ("TEST-tools-pub", "public", "FY2022"),
            ("TEST-tools-pub", "public", "FY2023 Q2"),
            ("TEST-tools-int", "internal", "FY2022"),
        ):
            e = s.query(EntityRow).filter_by(name=name).one_or_none()
            if e is None:
                e = EntityRow(name=name, entity_type="company")
                s.add(e)
                s.flush()
            s.add(
                DocumentRow(
                    entity_id=e.id,
                    title=f"{name}-{period}",
                    doc_type="10-K",
                    raw_hash=f"{name}{period}",
                    acl_scope=scope,
                    fiscal_period=period,
                )
            )
        s.flush()
        yield s
    finally:
        s.close()
        tx.rollback()
        conn.close()


def make(s: Session, *scopes: str) -> tuple[FilingTools, FakePipe]:
    p = FakePipe(s, scopes)
    return FilingTools(cast(Any, p)), p


def test_period_and_entity_become_sql_filters(s: Session) -> None:
    t, p = make(s, "public")
    t.search("sales", "TEST-tools-pub", "FY2022", CostMeter())
    t.search("sales", "TEST-tools-pub", "Q2 FY2023", CostMeter())
    f1, f2 = p.filters
    assert f1 is not None and f1.years == (2022,) and len(f1.entity_ids) == 1
    assert f2 is not None and len(f2.document_ids) == 1


def test_unknown_period_lists_the_valid_ones(s: Session) -> None:
    t, p = make(s, "public")
    with pytest.raises(ToolArgError, match="FY2022, FY2023 Q2"):
        t.search("sales", "TEST-tools-pub", "FY1999", CostMeter())
    with pytest.raises(ToolArgError):
        t.search("sales", "TEST-tools-pub", "last year", CostMeter())
    with pytest.raises(ToolArgError):
        t.search("  ", None, None, CostMeter())
    assert p.filters == []


def test_a_restricted_company_does_not_exist_for_the_public_role(s: Session) -> None:
    pub, _ = make(s, "public")
    with pytest.raises(ToolArgError) as e:
        pub.search("sales", "TEST-tools-int", None, CostMeter())
    assert "Companies:" in str(e.value) and "TEST-tools-int," not in str(e.value)
    with pytest.raises(ToolArgError):
        pub.fact("TEST-tools-int", "Revenue", "FY2022")
    internal, p = make(s, "public", "analyst", "internal")
    internal.search("sales", "TEST-tools-int", "FY2022", CostMeter())
    assert len(p.filters) == 1


def test_unknown_concept_is_refused(s: Session) -> None:
    t, _ = make(s, "public")
    with pytest.raises(ToolArgError, match="unknown concept"):
        t.fact("TEST-tools-pub", "Vibes", "FY2022")
    assert t.fact("TEST-tools-pub", "Revenue", "FY2022").status == "not_found"
