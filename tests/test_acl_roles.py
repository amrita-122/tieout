"""Demo roles (ADR 0044): signed cookie + nested scopes; API visibility per role."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tieout.api import session as sess
from tieout.api.app import app, db
from tieout.config import get_settings
from tieout.db import DocumentRow, EntityRow, get_engine


def test_sign_verify_and_tampering() -> None:
    v = sess.sign("analyst", "s3cret")
    assert sess.verify(v, "s3cret") == "analyst"
    assert sess.verify(v, "other-secret") == "public"  # wrong key
    assert sess.verify(v.replace("analyst", "internal"), "s3cret") == "public"  # forged role
    assert sess.verify("internal", "s3cret") == "public"  # unsigned
    assert sess.verify(v, None) == "public"  # no secret configured
    assert sess.verify(None, "s3cret") == "public"
    with pytest.raises(ValueError):
        sess.sign("admin", "s3cret")


def test_scopes_are_nested() -> None:
    r = sess.ROLE_SCOPES
    assert set(r["public"]) < set(r["analyst"]) < set(r["internal"])
    assert "internal" not in r["analyst"]


@pytest.fixture
def session() -> Iterator[Session]:
    try:
        conn = get_engine().connect()
    except OperationalError:
        pytest.skip("local Postgres not running")
    tx = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield s
    finally:
        s.close()
        tx.rollback()
        conn.close()


@pytest.mark.db
def test_api_visibility_follows_the_signed_role(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ent = EntityRow(name="TEST-acl-ent", entity_type="company")
    session.add(ent)
    session.flush()
    ids = {}
    for scope in ("public", "analyst", "internal"):
        d = DocumentRow(
            entity_id=ent.id,
            title=f"TEST-{scope}",
            doc_type="synthetic-note",
            raw_hash=scope[0] * 64,
            acl_scope=scope,
        )
        session.add(d)
        session.flush()
        ids[scope] = d.id
    app.dependency_overrides[db] = lambda: session
    try:
        c = TestClient(app)

        def visible() -> set[str]:
            return {f["title"] for f in c.get(f"/entities/{ent.id}/documents").json()}

        monkeypatch.setattr(get_settings(), "session_secret", None)
        assert c.post("/session/role", json={"role": "internal"}).status_code == 503
        assert visible() == {"TEST-public"}

        monkeypatch.setattr(get_settings(), "session_secret", "test-secret")
        assert c.post("/session/role", json={"role": "root"}).status_code == 422
        assert c.post("/session/role", json={"role": "analyst"}).json() == {"role": "analyst"}
        assert c.get("/health").json()["role"] == "analyst"
        assert visible() == {"TEST-public", "TEST-analyst"}
        c.post("/session/role", json={"role": "internal"})
        assert visible() == {"TEST-public", "TEST-analyst", "TEST-internal"}

        c.cookies.clear()
        c.cookies.set(sess.COOKIE, "internal.deadbeef")  # forged cookie → public
        assert visible() == {"TEST-public"}
        assert c.get(f"/documents/{ids['internal']}/changes").status_code == 404
    finally:
        app.dependency_overrides.clear()
